# Aurora — document maître d’architecture, d’exploitation et d’amélioration

**Référence documentaire unique. Mise à jour ciblée : 21 novembre 2026. Inventaire initial : 24 septembre 2026. Langue : français.**

Ce fichier réunit AuroraIA, Aurora Remote CLI et le dépôt de découverte `aurora-live`. Le mode « standard » désigne ici l’application native Tauri et son interface web habituelle ; il ne faut pas le confondre avec le niveau de permissions CLI `STANDARD`.

Lire [AGENTS.md](AGENTS.md) pour les règles de travail. Commencer par les sections 1 à 5 pour comprendre le système ; consulter ensuite le domaine concerné. L’index des sources et l’annexe des instructions permettent de rester dans ce fichier pour une analyse d’ensemble. Une correction précise exige toutefois de vérifier le code concerné et les tests : aucune documentation ne remplace une analyse exhaustive du comportement.

## Sommaire

- [1. Portée et preuves](#portee)
- [2. Vue d’ensemble](#ensemble)
- [3. Composants, processus et données](#composants)
- [4. Application standard, web distant et CLI](#parite)
- [5. Constats et priorités](#priorites)
- [6. Interface et état](#interface)
- [7. Modules fonctionnels](#modules)
- [8. Bridge et contrats HTTP](#bridge)
- [9. Missions, bus et mémoire](#missions)
- [10. CLI, connexion et livraison](#cli)
- [11. Tunnel et découverte](#tunnel)
- [12. Agents, commandes et skills](#agents)
- [13. Entraînement et modèles audités](#entrainement)
- [14. Stockage, RAM et GPU](#ressources)
- [15. Exploitation et diagnostic](#exploitation)
- [16. Contrats à harmoniser](#contrats)
- [17. Validation et critères de qualité](#validation)
- [18. Conservation documentaire et maintenance](#documentation)
- [19. Index mécanique du code et des routes](#index)
- [20. Instructions et fichiers de compatibilité exportables](#exports)

<a id="portee"></a>
## 1. Portée et preuves

### 1.1 Ce qui a été examiné

Trois dépôts voisins : `AuroraIA/`, `aurora-remote-cli/`, `aurora-live/`. Les chemins sans préfixe de dépôt sont relatifs à AuroraIA. `../aurora-remote-cli/` contient le client Python ; `../aurora-live/` publie un état et une adresse, pas le moteur IA.

La cartographie initiale du 24 septembre couvrait **1 967 fichiers source/configuration/script et 654 710 lignes**  dont 1 926 fichiers dans AuroraIA et 41 dans le CLI. C’est une cartographie mécanique, **pas une affirmation de lecture sémantique de chaque ligne**. Les points d’entrée, transports, principaux orchestrateurs, registres, modèles, configurations et chemins de stockage ont été examinés directement. L’inventaire retient les fichiers Git et les nouveaux fichiers applicatifs visibles ; il exclut poids, caches, dépendances téléchargées, sorties, bases et secrets.

Le parseur initial trouvait **598 décorateurs de routes** dans cet ensemble, qui inclut aussi tests, outils et sauvegardes. Le bridge principal en définit **14** et les **26 fichiers de blueprints en définissent 280**. Ces 294 déclarations ne prouvent pas que 294 routes sont actives : l’enregistrement des blueprints peut échouer, et certains services enregistrent leurs routes autrement. Ne jamais réutiliser le nombre historique « 237 routes » sans préciser sa date et sa méthode.

Dans la consolidation initiale, les modifications locales préexistantes avaient été prises en compte telles qu’elles étaient sur disque. Elles ne sont ni annulées ni présentées comme des modifications de cette consolidation. Le manifeste `scripts/documentation/source_inventory.json` contient les empreintes du code examiné. Le relevé initial de 1 939 fichiers a été complété par les sources HTML, C/C++/CUDA et configurations de déploiement. Les scripts de documentation ajoutés par la consolidation sont hors de ce relevé applicatif.

### 1.1.1 Inventaire courant et frontière de l’audit, 15 octobre 2026

Le catalogue actuel est [scripts/documentation/architecture_catalog.json](scripts/documentation/architecture_catalog.json). Le relevé indexé de cette évolution contient **2202 sources, 731516 lignes et 644 déclarations de routes littérales** : AuroraIA 2040, aurora-remote-cli 158, aurora-live 4. Il couvre les sources indexées Git du dépôt principal et les sources `origin/main` des dépôts voisins disponibles. Il relève chemins, lignes, empreintes et déclarations HTTP Python littérales (fixtures de test comprises), **sans importer ni exécuter les services**. Les brouillons non indexés, poids, secrets, dépendances installées, livraisons et état généré `aurora-live/status.json` sont exclus. Les sources vendoriées suivies par Git peuvent être comptées ; le nombre de lignes n’est donc pas une mesure du code original ni de la qualité.

Le manifeste `source_inventory.json` et les comptes de la section 19 restent l’inventaire historique de septembre. Le nouveau contrôle détecte les ajouts et suppressions aussi bien que les changements, ce que l’ancien relevé d’empreintes ne couvrait pas. `doc_master.py --check-code` utilise désormais le catalogue courant lorsqu’il existe. **Le contrôle porte sur l’index Git**, pas sur des modifications locales non indexées ; une correction à publier doit être indexée avant ce contrôle. Les dépôts voisins absents sont signalés comme non contrôlés ; ils ne sont pas simulés.

La cartographie des fonctionnalités qui suit décrit toutes les familles applicatives repérées. Elle ne prétend pas qu’une lecture mécanique révèle chaque comportement implicite, qu’un type UI correspond à un module visible ou que chaque route est enregistrée au démarrage. Les déclarations dynamiques, payloads, politiques d’accès et moteurs réellement chargés demandent les contrôles de domaine et de runtime.

### 1.2 Niveaux de certitude à employer

| Marque | Signification | Ce que cela ne prouve pas |
|---|---|---|
| Code vérifié | Chemin ou comportement lu dans les sources citées | Qu’il s’exécute dans chaque déploiement |
| Observation locale datée | Mesure ou requête effectuée sur ce PC | Que l’état persiste après un redémarrage |
| Test ciblé | Cas et assertions réellement exécutés | La qualité générale de toutes les générations |
| Historique | Ancien audit, journal ou proposition archivé | Que son défaut ou son résultat est encore actuel |
| Proposition | Modification suggérée, avec critère d’acceptation | Qu’elle est déjà implémentée |

### 1.3 État historique observé pendant la consolidation du 24 septembre

- Bridge 3001, Ollama 11434, ComfyUI 8188, service des adaptateurs 11435 et viewer 3009 présents. Les contrôles locaux de statut et d’authentification du CLI répondent.
- À cet instant, **aucune écoute n’est constatée sur 3002 ni 1420**. Le bus des missions et Vite doivent être vérifiés avant d’annoncer un fonctionnement de bout en bout. L’interface peut aussi être servie par un bundle compilé ; l’absence de Vite ne suffit pas à conclure que toute interface est indisponible.
- Le CLI s’importe avec le Python système et son aide fonctionne. Le Python `application/.venv/bin/python` manque de `prompt_toolkit` pour cette entrée CLI : cet environnement est celui du backend, pas nécessairement celui du client.
- Le validateur historique `.claude/hooks/validate_agents.py` échoue déjà avant consolidation avec **38 incohérences de rattachement au tracker**. **39 fichiers d’agents** existent ; plusieurs documents et réponses API annoncent encore 37. Ne pas confondre leur présence avec leur activation.
- Aucun test de génération lourde, mission distante publique, entraînement, publication GitHub ou déploiement n’a été lancé pour écrire cette documentation.

### 1.4 Maintenance du 4 octobre 2026 : observations et limites

Le PC utilisait le 4 octobre le noyau `7.0.0-34-generic`, sans module NVIDIA pour ce noyau (le module installé correspondait alors à `7.0.0-31-generic`). **Observation locale datée du 16 octobre 2026 :** le PC fonctionne désormais sous le noyau `7.0.0-38-generic` avec le pilote NVIDIA `595.91.07` et `CUDA 13.2` actifs sur la `NVIDIA GeForce RTX 5070 Ti` (`16 303 MiB` de VRAM) ; `nvidia-smi`, `ComfyUI` (port 8188), `ollama`, `bridge_server.py` (port 3001), `aurora_agi_daemon.py` (port 3002) et `persistent-workspace.mjs` (port 3034) sont opérationnels. Les modules Image (`upscaleImage.ts`, `image_module_engine.py`) et 3D (`ModelView.tsx`) intègrent la super-résolution 8K/16K Ultra-Master (`16384×16384`, pyramide Laplacienne 2-octaves anti-halo, Normal Map multi-octave Scharr+Sobel, Roughness Map, AO Cavity Map et raffinement géométrique pur de Taubin $\lambda/\mu$ verrouillant les arêtes vives $>32^\circ$), tandis que l'exécuteur du module Code (`codeExecutorQualityContract.ts`, `codeDesignPolishGate.ts`) injecte les contrats de Motion Design physique (`cubic-bezier`, cascade `--stagger-index`, spotlight `--mouse-x`, `requestAnimationFrame` Lerp) sur tous les fichiers visuels (y compris `.tsx`/`.jsx`/`.vue`/`.svelte`) ainsi que le contrat d'architecture et de performance backend sur les cibles serveur/API. Le démarrage courant n'utilise pas une option recovery dans `/proc/cmdline`. L'utilisateur confirme que le message « safe mode » demandait F1 pour entrer dans le BIOS/UEFI : c'est une alerte du firmware, distincte de la panne NVIDIA sous Ubuntu. La carte mère est une ASUS ROG CROSSHAIR X870E HERO, BIOS 2306 du 15 juin 2026. [ASUS décrit plusieurs causes possibles d'une invite F1](https://www.asus.com/support/faq/1029955/) ; le message exact et sa cause restent inconnus. Le manque de stockage n'est pas une cause démontrée. Aucun réglage BIOS n'a été modifié. Le montage optionnel `AURORA_MODELS` est absent, avec `nofail` et un délai de 10 secondes.

Environ 114 Gio sont disponibles sur le SSD après le nettoyage de 339,9 Mio de caches reconstruisibles et de l'installeur VS Code déjà installé. Les poids, environnements, données, conversations, sorties et worktrees ont été conservés. Les six services utilisateur Aurora sont arrêtés et désactivés temporairement au démarrage ; Ollama système reste actif sans modèle résident, faute de droits administrateur pour l'arrêter. Aucun tunnel public n'est lancé et la découverte `aurora-live` est fermée.

Le CLI local était sur `master`, 15 commits derrière `origin/main`. Sa branche `main` contient désormais JOBIA 1.2.1, les commandes locales adaptatives et les thèmes existants, plus les correctifs de raccordement décrits en section 10. Le serveur a incorporé le registre applicatif de `origin/main` et les métriques locales non publiées. Les sources indispensables `cli_artifacts.py`, `comfy_runtime.py` et `neural_process.py` sont ajoutées au suivi Git : elles étaient importées par du code suivi mais restaient uniquement locales.

Les contrôles exécutés comprennent les tests CLI et serveur avec modèles substitués, les types TypeScript, le build web et la conformance comportementale existante. Ils ne prouvent ni une génération réelle, ni le trajet public SSE, ni la compatibilité sur un Windows/macOS réel, ni une AGI. Les relevés JSON et journaux détaillés restent privés dans `~/maintenance-pc-2026-10-04`. L'index et les empreintes de septembre restent historiques ; `--check-code` signale les écarts encore à revoir, sans les approuver automatiquement.

### Correction de contexte du 31 octobre 2026

Observation en lecture seule : plusieurs missions CLI acceptées échouaient ensuite dans Ollama `/api/chat`. Son journal indique 14 233 tokens pour une fenêtre réelle de 4 096 ; le transport masquait le corps du HTTP 400. Le gateway reconnaît désormais ce diagnostic borné et n'expose que ses comptes numériques, jamais le corps brut ou une URL potentiellement sensible. Les autres refus gardent leur statut HTTP.

Avant toute sortie du modèle, la boucle peut réessayer une seule fois avec les budgets recalculés depuis ces mesures (marge de 15 % pour le gabarit et réserve de réponse). Le protocole compact découvre compétences et rôles à la demande au lieu de réinjecter leur catalogue complet. Objectif immuable, critères, permissions et barrières contre la répétition d'actions restent conservés. Une augmentation de contexte éventuelle reste soumise à la limite automatique et à la réserve mémoire existantes ; aucun agrandissement global de configuration. Une réponse partielle ou un second refus ne déclenche pas de nouvelle tentative.

Les événements token de la boucle d’action portent le champ additif `channel: tool_call` : ce JSON de commande ne constitue pas une réponse conversationnelle. Les clients peuvent conserver le flux dans leur journal de diagnostic et afficher la phase puis le résultat vérifié dans la conversation. Les anciens événements sans channel restent compatibles.

Preuves : neuf jobs GitHub réussis avant fusion de la PR #16 en 58e4b07 ; le job Windows 3.10 compte 603 tests réussis, 15 ignorés et 241 sous-tests. Les tests HTTP n'effectuent aucune inférence et ne prouvent pas la qualité d'une génération 3D ou la disponibilité de tous les moteurs. Activation ensuite limitée à llm_gateway.py et mission_agent.py sur le PC, avec empreintes préalables, sauvegarde de leurs brouillons et adaptation conservant les autres fonctions. Les 26 tests de transport passent contre ces fichiers appliqués. Après vérification de l'absence de demande en file et de bail actif, le superviseur existant a redémarré le seul démon AGI ; son bus IPC et le bridge sont sains, aucun modèle n'a été chargé. La copie PC conserve d'autres modifications non publiées et n'est pas identique au main GitHub.

### 1.5 Missions vérifiables et interface terminal JOBIA 1.3.0

Le moteur des missions conserve l'objectif original séparément du contexte de dialogue, de la mémoire et des conseils. Une boucle unique remplace l'Oracle et le Gardien exécutés systématiquement avant chaque tâche. Elle établit un plan pour les actions, découvre les scripts disponibles, expérimente, conserve les observations et vérifie les critères avant de terminer. Une revue avec un contexte LLM séparé recherche les écarts ; c'est un jugement du modèle, pas une preuve empirique ni une note de qualité.

`agi_core/mission_store.py` conserve les demandes, événements numérotés, états et checkpoints dans SQLite. Les clés d'idempotence évitent une seconde acceptation de la même requête ; un bail désigne un seul exécutant et rejette les événements/checkpoints de son prédécesseur. Les opérations de fichiers volumineuses s'exécutent hors de la boucle asynchrone pour laisser passer arrêt et renouvellement du bail. Le bridge peut être redémarré sans perdre le flux. Une action interrompue reste de résultat inconnu : sa reprise impose d'inspecter l'état avant de la réexécuter. Cela ne garantit pas une transaction exactement une fois avec chaque outil externe.

JOBIA 1.3.0 ajoute une interface plein écran réelle avec conversation persistante, plan, critères, observations, fichiers reçus, choix de thème/modèle, journal, arrêt et reprise. Les tours précédents sont transmis au pont comme contexte consultatif borné, séparé de la requête actuelle ; une demande incertaine conserve exactement son payload et sa clé pour réessayer son acceptation. Les opérations locales de cette interface sont exécutées dans un processus séparé pour permettre l'arrêt de l'arbre de processus. Les scripts d'installation Linux/macOS et Windows partagent toujours le même installateur ; la détection de version Windows est corrigée et la mise à jour ne force plus la réinstallation de toutes les dépendances.

Le premier passage CI a détecté des hypothèses POSIX dans les anciens tests CLI et deux lacunes Windows : l'occupation mémoire dépendait de `ps`, et les chemins système n'étaient pas comparés comme des chemins natifs. Le gouverneur utilise désormais les mesures résidentes de `psutil` sur les trois plateformes ; les protections de provisioning résolvent aussi Windows, Program Files et ProgramData avec leurs règles de casse/volume. Une cible de provisioning résolue doit rester dans son répertoire, y compris lorsqu'un lien symbolique mène à une cible extérieure déjà existante. Les assertions de bits POSIX ne sont pas présentées comme des mesures des ACL NTFS. Aucun processus utilisateur n'est arrêté par l'attente de mémoire.

La mémoire SQLite ferme explicitement chaque connexion après lecture/écriture : le contexte transactionnel SQLite ne ferme pas lui-même le fichier. Cette correction évite les descripteurs en attente de ramasse-miettes et les fichiers encore verrouillés sous Windows/Python 3.13.

Les réglages Ollama sont ceux du modèle/moteur par défaut, avec surcharge explicite `AURORA_MODEL_OPTIONS`. Les durées et débits viennent des réponses du moteur, sans score de performance inventé. Les outils et l'historique envoyés au modèle restent bornés ; le journal durable conserve les événements. La concurrence est configurable et vaut un par défaut pour éviter de multiplier les chargements sans mesure de capacité. Les analyses de fond sont facultatives et désactivées par défaut pour privilégier la requête en cours. L'état observable du runtime n'est pas une preuve de conscience subjective.

Les tests utilisent des modèles substitués et des services HTTP temporaires : écritures/lectures et commandes réelles dans des dossiers temporaires, critères échoués puis réparés, coupure après un effet sans rejeu automatique, idempotence, bail, SQLite après réouverture, SSE après reconstruction du bridge, revue refusant une conclusion non étayée et vrai clavier de l'interface plein écran. Le stockage Auto-RL utilise des verrous Windows/POSIX et des fichiers UTF-8 ; cela ne rend pas son contrôleur d'entraînement Linux portable. Les workflows GitHub ajoutent une matrice Linux/Windows/macOS et Python 3.10/3.13 ; leur résultat est à consulter pour le commit publié. Aucun essai réel des modèles, aucune connexion MCP effective, aucun tunnel public ni unification complète des pipelines React/CLI n'est démontré par ces contrôles.

Validation finale observée le 4 octobre : **716 tests CLI et 97 tests serveur/Auto-RL réussis localement**, respectivement 18 tests ignorés/5 sous-tests et 6 sous-tests. Les six configurations de la [matrice CLI au commit `f24286e`](https://github.com/juancodepyandc/aurora-remote-cli/actions/runs/37172284511) et les six de la [matrice serveur au commit `ad14c20`](https://github.com/juancodepyandc/juan-of-bike-ia-linux/actions/runs/37172228136) réussissent sur Linux, Windows et macOS, avec Python 3.10 et 3.13. Les exclusions POSIX et dépendances facultatives sont visibles dans les journaux de chaque job. L'installation réelle locale de JOBIA 1.3.0, son démarrage et la correspondance des sources installées sont vérifiés. Un aperçu du vrai rendu prompt_toolkit, sans mission ni inférence synthétique, et les journaux restent privés dans `~/maintenance-agi-2026-10-04`. Ces résultats valident les cas exécutés ; ils ne mesurent pas la qualité des modèles et ne certifient pas tous les moteurs de chaque module sur chaque OS.

### 1.6 Essais initiaux de modèles réels sur CPU, jusqu'au commit `71efc87`

Le 4 octobre, des essais utilisent réellement Ollama 0.31.1 et les poids installés, sans modèle substitué ni tunnel public. `qwen3-coder:30b` charge environ 19,05 Go dans la RAM, avec `size_vram=0` et une fenêtre réelle de 4 096 tokens. Le PC a 30 Gio de RAM ; le pilote NVIDIA reste indisponible. Le modèle principal `qwen3-coder-next:q4_K_M`, dont les poids font environ 51,74 Go, n'est pas chargé sur ce CPU. Les réglages d'échantillonnage restent natifs, sans note de performance inventée. Les résultats détaillés restent privés dans `~/maintenance-agi-2026-10-04/tests-reels`.

Le parcours testé relie le CLI installé, les routes CLI/authentification de production, le flux SSE, le bus IPC, le daemon et le vrai moteur Ollama, avec des données et dossiers isolés. Le lancement du bridge utilise un bootstrap privé qui évite la publication Gist, le tunnel et les tâches de préchauffage du démarrage complet : il ne constitue pas une validation de toutes les routes natives/web. Le vrai clavier de l'application plein écran prompt_toolkit, avec entrée programmée et affichage factice, accomplit une mission de lecture avec le vrai modèle et conserve sa conversation ; cela ne certifie pas la qualité visuelle sur chaque terminal.

Les essais exposent des limites : deux calculs directs d'optimisation sont faux ; la comparaison de relevés et la reconnaissance d'une donnée manquante réussissent. Avec Python, le modèle trouve le bon optimum, 64 pièces pour 136 unités, mais les premières missions échouent sur l'écriture ou les clés JSON demandées. Après le premier correctif de format, une fonction d'union d'intervalles passe 56 cas indépendants, tandis que la mission ne converge pas : le modèle a inventé une valeur attendue incorrecte dans ses propres tests. Un rôle et un skill sont effectivement créés ; le worker CSV omet une ligne et ne termine pas correctement. Un essai de rôle arrêté par l'opérateur est explicitement exclu des conclusions sur l'autonomie.

Ces observations conduisent aux correctifs suivants :

- Les appels d'outils et les verdicts de revue utilisent le [format structuré natif d'Ollama](https://docs.ollama.com/capabilities/structured-outputs), avec validation côté application. La lecture d'un petit fichier donne son empreinte sur les octets réellement observés ; une écriture gardée exige cette empreinte et signale clairement son incompatibilité avec un fichier neuf. Les vérifications rejettent les champs inconnus au lieu de les ignorer, et expliquent les erreurs de forme d'`argv`.
- Le budget d'historique tient compte de la fenêtre du runner chargé et du rapport caractères/tokens observé sur les petits prompts, avec réserve fondée sur les réponses mesurées. C'est une estimation, pas un tokenizer exact ni une augmentation automatique de la capacité du modèle. L'objectif et l'état indispensable restent conservés ; le début et la fin d'une dernière observation trop longue sont explicitement présentés comme tronqués. La revue est aussi bornée et lit les fichiers de sortie actuels : un ancien hash ou des constantes retapées dans un test ne prouvent pas leur contenu sémantique.
- Avant de lancer un processus, le checkpoint enregistre son identité. Après interruption, la même commande reconnue est bloquée, y compris ses alias Python, ses drapeaux et l'enveloppe `timeout` ; les anciens checkpoints `run_command` sont pris en charge. Les shells opaques restent comparés par leur texte exact. Ce mécanisme ne constitue ni un sandbox OS, ni une transaction exactement une fois pour tout shell, worker ou outil externe. Les publications de fragments ne génèrent plus le journal INFO répétitif du bus.

Avant le durcissement de la section 1.7, le dernier essai réel de reprise conserve l'objectif, le script et le checkpoint, arrête le processus, redémarre le bridge et le daemon, puis conserve exactement une invocation observée et un compteur à 1. Deux tentatives de rejeu sont empêchées par le moteur ; le fichier final porte la mention de reprise demandée. Malgré ces faits, la revue du modèle rejette à tort la récupération autorisée et la mission termine `blocked`. **La protection contre ces rejeux est observée ; la réussite autonome complète de cette mission ne l'est pas dans cet essai initial.** La revue est un garde de conclusion fondé sur un jugement LLM susceptible de faux positifs et négatifs, pas une preuve empirique. L'inspection de l'état seule n'empêchait pas les rejeux dans les essais antérieurs.

Un test direct de vision CPU avec `qwen3-vl:8b` reconnaît les formes, leurs couleurs et leur ordre, ainsi que le nombre imprimé 73, sur une image de référence construite par code. Le trajet complet de cette requête prend 51,01 secondes, avec `size_vram=0` ; la requête indique qu'il existe trois formes. Cela valide ce seul cas d'identification et de lecture, sans mesure aveugle de comptage, sans passage par le module Image/3D et sans génération FLUX/TRELLIS.

Les contrôles de régression locaux atteignent **110 tests réussis et 9 sous-tests**, avec des modèles substitués pour ces tests logiciels. Les essais réels ne démontrent pas une AGI, une conscience subjective, tous les modules, un trajet public, une connexion MCP effective ou une compatibilité de chaque moteur sur chaque OS. Les services de test et les modèles résidents sont arrêtés à la fin ; les services utilisateur restent dans leur état arrêté/désactivé. Le résultat de la matrice du commit publié est consigné avec les preuves finales, distinctement des générations Image/3D GPU encore bloquées.

### 1.7 Contrats d'outils et évaluation indépendante des missions

La régression réelle de la section 1.6 motive un durcissement du protocole de mission : `agi_core/mission_protocol.py` décrit les arguments de chaque outil pour le décodage structuré Ollama. Le schéma ne propose que les outils permis au niveau courant ; après `set_plan`, chaque contrôle doit citer l'un des critères exacts du plan dans l'exécuteur. Le décodage cible les critères encore non vérifiés ; lorsque tous le sont, il permet aussi de les recontrôler. L'état envoyé au modèle et chaque résultat d'outil rappellent les critères manquants. L'exécuteur contrôle les arguments avant les effets, rejette les champs inconnus et les choix ambigus entre `argv` et `command`, et valide le statut de conclusion. Cela corrige la forme des appels ; un schéma JSON ne garantit pas la justesse du raisonnement.

`verify` dispose de contrôles `text` et `json` sur les octets effectivement lus, avec empreinte SHA-256. Le texte vérifie une égalité ou une inclusion ; le JSON vérifie une valeur complète, les clés exactes et/ou les types déclarés. Les clés dupliquées, valeurs non finies et confusions entre booléen et entier sont rejetées. Les contrôles de commande exigent le code de sortie 0 par défaut ; `expected_exit_code` permet de vérifier explicitement une erreur attendue avec sa sortie réellement observée. Une exception ne passe pas automatiquement le contrôle. Les contrôles purs de fichiers/texte/JSON sont relancés avant et après la revue, sans rejouer les commandes ; un changement d'empreinte impose une nouvelle vérification. Les lectures sont bornées par le budget de sortie configuré ; les gros fichiers demandent une vérification en flux par commande. Un contrôle des clés seul ne prouve ni les valeurs ni l'optimalité d'un calcul. Le modèle reste responsable d'associer ses contrôles aux vrais critères demandés.

Un lot partiellement échoué conserve la réussite des seuls critères dont tous les contrôles du lot réussissent ; un nouveau contrôle échoué retire la validation précédente de ce critère. Les contrôles purs enregistrés sont dédupliqués. Une écriture strictement identique aux octets UTF-8 présents conserve leur date et les validations, avec `changed=false` ; une mutation réelle invalide les contrôles. Les écritures atomiques préservent les sauts de ligne fournis sur Windows comme sur POSIX.

Le budget de contexte se réajuste aussi sur des historiques denses lorsque leur nombre de tokens laisse la place à la plus longue réponse mesurée. Une fenêtre saturée réduit l'estimation précédente selon le déficit de tokens observé, sans réapprendre un ratio gonflé par une entrée éventuellement tronquée. Les budgets n'augmentent pas à partir de prompts plus clairsemés ; le changement de modèle remet la calibration à zéro. Cela reste une estimation caractères/tokens, pas une garantie de tokenizer ni une extension de la fenêtre. Un contexte trop petit pour l'objectif et l'état obligatoires produit une erreur explicite avec travail conservé.

`inspect_csv` lit un instantané borné des octets du CSV sans mutation et renvoie son empreinte, les colonnes, le nombre de lignes de données et, pour les colonnes déclarées entières, compte/somme/min/max exacts. Il utilise `csv.DictReader` sans sauter une deuxième fois l'en-tête, prend en charge BOM UTF-8, CRLF et champs cités multilignes, et rejette les en-têtes dupliqués, lignes incohérentes et valeurs non entières demandées. L'aperçu peut être tronqué ; les agrégats portent sur toutes les lignes de l'instantané. Un CSV dépassant la borne doit être traité par un outil en flux.

Toute conclusion `completed` passe par la revue, y compris lorsque le modèle n'a établi aucun plan. La revue exige pour chaque objection une citation exacte de la requête et des identifiants d'observations disponibles, ou une liste vide pour une preuve absente. Un verdict rejeté ou mal formé est réexaminé une fois dans un contexte séparé. Les objections contradictoires, citations absentes de la requête et identifiants inventés ne sont pas acceptés comme verdict valide. Une citation valide peut néanmoins être interprétée à tort. La reprise autorisée et les corrections qui remplacent des tentatives échouées sont explicitement prises en compte. Les deux passages utilisent le même modèle : cette validation syntaxique et cette relecture restent des jugements susceptibles d'erreurs sémantiques ; elles n'équivalent pas à une preuve indépendante de qualité.

Les observations de processus conservent l'identité, le lancement effectif, la sortie capturée et le statut. Après annulation, elles décrivent un résultat inconnu et sont transmises à la revue : un lancement prouvé ne devient pas une réussite inventée. Pour un ancien checkpoint, la reprise peut reconstruire cette observation à partir du `command_output` durable de l'action en attente ; une sortie absente ne prouve pas le lancement. La protection contre le rejeu garde les limites décrites en section 1.6.

Un rôle enregistré est transmis au worker comme contexte consultatif ; sa tâche originale reste distincte et ses permissions sont bornées par le parent. Les autres étapes du parent ne sont plus recopiées comme objectif du worker, pour limiter la répétition d'actions déjà effectuées. Le lancement crée un seul worker, sans l'étage intermédiaire précédent. Le rapport contient le statut, les critères et les dernières observations ; un worker `blocked` ne devient pas un contrôle réussi du parent. Un échec de worker annule et attend les autres tâches du groupe. La reprise rafraîchit les instructions du protocole sans changer l'objectif conservé.

`scripts/evaluation/mission_regression.py` fournit des missions locales avec de nouvelles données reproductibles par seed : optimisation entière, CSV avec rôle/skill/worker et correction d'union d'intervalles. Les évaluateurs contrôlent les fichiers réels, les types, les contraintes, les octets de l'entrée CSV et 85 cas de code indépendants. La réussite exige aussi le statut `completed` ; un code correct produit par une mission non terminée reste un résultat partiel. Les seeds font varier les fixtures, pas les réponses du modèle. Ce corpus étroit ne mesure pas tous les domaines et ne fournit aucune certification AGI. Les commandes utilisent toujours l'hôte sans sandbox OS ; les cas ne sont pas présentés comme un benchmark sécurisé contre l'accès aux évaluateurs.

Exemple après vérification du modèle réellement disponible, avec le Python applicatif et un nouveau dossier de preuves :

```bash
application/.venv/bin/python scripts/evaluation/mission_regression.py \
  --model MODELE_INSTALLE --output /CHEMIN/PRIVE/NOUVEAU_DOSSIER --seed 15791
```

L'évaluateur ne démarre aucun service, ne remplace aucune réponse et n'entraîne aucun modèle. Il conserve les paramètres natifs ou les surcharges explicites, les durées et métriques réelles, les prompts, les événements et les empreintes des sources. `--case` sélectionne un cas et `--timeout` fixe son délai explicite, par défaut 480 secondes ; cette limite figure dans les résultats avec le statut, le plan et les critères finaux. Les seeds des cas restent identiques entre un corpus complet et une sélection. Le code retour vaut 1 lorsqu'au moins une mission échoue. Le parcours CLI/SSE/IPC et la reprise après redémarrage demandent leurs essais séparés ; les preuves locales ne certifient pas le tunnel ou les moteurs Image/3D.

Observations du 4 octobre pendant ces correctifs : deux reprises réelles après arrêt, redémarrage du bridge/daemon et reprise terminent `completed`, en 259,13 puis 155,25 secondes. Chacune conserve le compteur à 1, une seule invocation observée, le script et l'objectif originaux, avec inspection avant les nouveaux effets. Le corpus de seed `281049713` termine l'optimisation en 244,34 secondes avec l'optimum indépendant 54, et la correction de code en 145,55 secondes avec 85 cas indépendants réussis. Son CSV échoue au délai de 480 secondes ; l'essai suivant à 900 secondes termine son premier worker avec les bonnes valeurs 8/-25 mais relance un audit et ne crée pas `summary.json`. Les premières tentatives échouées restent conservées : ces reprises et ces succès ne sont pas un taux de réussite général. Les fichiers `results.json` privés conservent l'empreinte de la version de source de chaque passage, distincte des correctifs ultérieurs de progression et de contexte.

Les contrôles logiciels de cette version atteignent **134 tests réussis et 29 sous-tests**, avec modèles substitués pour ces tests logiciels. Les mesures réelles utilisent toujours `qwen3-coder:30b` sur CPU et les réglages natifs ; le modèle principal, les générations Image/3D GPU, le tunnel public et chaque module sur chaque OS restent non validés. Ni ces tests, ni l'introspection du runtime ne démontrent une AGI ou une conscience subjective. Les résultats CI du commit publié et les essais supplémentaires sont consignés séparément avec les preuves finales privées.

Au commit `e60655a`, les six configurations de la [matrice des contrats de mission](https://github.com/juancodepyandc/juan-of-bike-ia-linux/actions/runs/37195658660) réussissent sur Linux, Windows et macOS, avec Python 3.10 et 3.13. L'essai CSV final de la même seed, avec adaptation du contexte et délai de 480 secondes, reste `stopped` sans `summary.json`. Son worker et sa revue acceptent à tort 7 lignes/-42, alors que `inspect_csv` mesure 8/-25 sur les octets inchangés ; le worker a de nouveau sauté la première ligne de données après l'en-tête. Le parent observe la contradiction, mais ne livre pas le fichier attendu. Le contexte reste mieux borné (budget final observé 13 186 caractères), sans résoudre cette erreur sémantique. **La délégation fiable et la revue de calcul restent donc non démontrées pour ce cas** ; des contrôles syntaxiques réussis ne permettent pas d'annoncer une AGI.

### 1.8 Contrats de délégation et calculs dérivés des entrées

L'échec CSV de la section 1.7 motive un contrôle `verify` de type `csv_json` : `path` désigne le CSV d'entrée, `json_path` le JSON livré, `row_field` la clé du nombre de lignes et `sum_fields` associe chaque clé JSON de somme à sa colonne CSV entière. Les noms et valeurs ne sont pas imposés par un cas d'évaluation. Le runtime calcule les agrégats depuis toutes les lignes de données puis compare les clés, types et valeurs du JSON complet. Il renvoie attendu/observé et les empreintes des deux fichiers ; `source_sha256` facultatif peut exiger la conservation des octets de l'entrée. Les lectures restent bornées comme `inspect_csv`. Le profil est celui des sommes entières, pas des décimales ou de tous les calculs tabulaires.

`spawn_agent` exige maintenant un lot non vide de `checks`, validé avant tout lancement, avec les critères exacts du parent. Le contrat est transmis au worker sans remplacer sa tâche originale ou ses permissions. Après les workers, le parent exécute lui-même ces contrôles ; `passed` exige leur réussite et le statut `completed` de tous les workers. Un rapport assuré ou une approbation du modèle ne remplace pas ce contrôle. Les critères effectivement contrôlés sont validés après les effets du worker ; les contrôles purs sont relus avant et après la revue finale. Le type `agent` vérifie l'existence et l'empreinte de la définition actuelle d'un rôle enregistré ; il ne prouve pas son exécution.

Une délégation acceptée dont tous les contrôles sont purs (fichier, texte, JSON, CSV/JSON, rôle enregistré) peut être réutilisée lorsque son contrat et toutes les empreintes observées restent identiques. Une entrée/sortie modifiée impose un nouvel essai. Les contrôles de commande et de source distante ne sont pas réutilisés automatiquement. Le cache borne ses derniers contrats dans le checkpoint ; ce mécanisme ne garantit pas une transaction exactement une fois avec n'importe quel worker ou outil externe. Les faits d'acceptation apparaissent avant les longs rapports dans les observations envoyées au modèle ; les extraits longs marquent explicitement la troncature.

Les créations d'extension identiques sont réutilisables : le skill conserve son fichier, le rôle son registre. Une définition différente produit un échec sans écraser la ressource existante ni invalider les contrôles par une mutation fictive. La comparaison de skills accepte les représentations LF/CRLF équivalentes sans réécrire leurs octets ; les nouveaux skills préservent les sauts de ligne fournis. Les fonctions publiques de création continuent de refuser un doublon ; seule la boucle de mission propose cette réutilisation explicitement marquée `changed=false`.

Le schéma commun aux contrôles `verify` et `spawn_agent` exige chaque champ `criterion` une seule fois, malgré leurs branches partagées en mémoire. Les alternatives d'appels structurés sont des objets complets : chaque outil contient ses arguments typés et ses champs obligatoires, y compris les variantes exclusives commande/argv et tâche/tâches. Les contraintes JSON et texte exigent aussi un contenu ou une structure à vérifier. Cela limite les formes invalides observées avec le décodage natif ; l'exécution valide encore les appels avant leurs effets. Les tests ciblés reproduisent le saut d'une ligne dans un vrai sous-processus, rejettent son JSON erroné malgré un worker `completed`, puis valident la réparation ; ils contrôlent aussi une modification de l'entrée, un conflit de ressource, les permissions, les octets BOM/CRLF et la conservation des faits devant un rapport volumineux. Les modèles y sont substitués. L'évaluateur réel ajoute un journal JSONL consultable pendant la mission ; son contrôle CSV exige une délégation réellement exécutée avec le rôle demandé et acceptée, en plus des fichiers et des chiffres corrects.

Les nouveaux plans structurés déclarent `required_tools`, les outils nécessaires à la demande originale, filtrés par les permissions. Les anciens plans et checkpoints restent acceptés sans ce champ. Le moteur conserve séparément les outils effectivement exécutés avec succès, dont ceux d'un worker accepté ; un appel rejeté ne figure pas dans ce registre. La fin `completed` exige aussi l'exécution des outils déclarés dans le plan courant. Les observations indiquent les actions encore manquantes et n'invitent à conclure qu'après leur réussite et les vérifications. Ce garde empêche de remplacer une délégation déclarée obligatoire par la simple présence d'un rôle. Le modèle choisit encore les exigences de son plan : le registre ne prouve pas, à lui seul, l'interprétation correcte de toute demande ni l'exécution d'une action qu'il a omise ou retirée du plan.

Ces contrats améliorent les preuves disponibles ; le modèle choisit encore les contrôles et leurs critères. Un contrôle de présence ou une existence de rôle reste insuffisant pour démontrer la justesse d'un calcul. La portée des essais réels et leurs empreintes sont conservées dans les résultats privés ; aucune certification générale d'AGI ou de conscience n'en découle.

Au commit `75181de`, les contrôles logiciels locaux atteignent **150 tests réussis et 47 sous-tests**, avec modèles substitués ; les six configurations de la [matrice serveur](https://github.com/juancodepyandc/juan-of-bike-ia-linux/actions/runs/37213032573) réussissent. Le premier essai intermédiaire des contrats (seed `281049713`, délai CSV 480 secondes) livre les bons chiffres 8/-25 et préserve l'entrée, mais ne lance pas correctement le worker et reste `stopped`. Il motive les corrections de schéma et de continuité décrites ci-dessus ; ce résultat partiel n'est pas compté comme une mission réussie.

Le corpus réel du commit `75181de` utilise une nouvelle seed `915470226`. L'optimisation réussit en 205,16 secondes avec un optimum indépendant de 60 pièces. Le CSV sauvegarde les bons chiffres 12/104 et préserve son entrée, mais la boucle annonce `completed` sans avoir exécuté la délégation : l'évaluation indépendante classe le cas en échec. La réparation de code passe 85 cas indépendants, mais la mission reste `stopped` à 480 secondes et n'est pas comptée comme réussie. Ces observations motivent le registre d'exécution et le schéma complet ci-dessus. Les essais suivants conservent leurs propres empreintes ; aucun résultat d'un code intermédiaire n'est attribué à sa version finale.

Le passage logiciel du commit `08e82c1` atteint **153 tests réussis et 47 sous-tests** ; les six configurations de sa [matrice serveur](https://github.com/juancodepyandc/juan-of-bike-ia-linux/actions/runs/37214496426) réussissent sur Linux/Windows/macOS, Python 3.10/3.13. Il vérifie notamment qu'une délégation déclarée mais rejetée empêche la fin `completed` même si le modèle approuverait le résultat, que le suivi indique cette action encore manquante, et que les outils exécutés par un worker accepté sont conservés. Un essai réel intermédiaire avec le schéma complet et le registre livre encore 8/-25 et préserve l'entrée, mais reste `stopped` à 480 secondes sans worker exécuté. Il révèle un contrat JSON sans contenu à vérifier et un message invitant trop tôt à conclure ; ces deux défauts sont corrigés au commit `08e82c1`.

L'essai réel final de `08e82c1` (seed de cas `915470227`, même modèle CPU et paramètres natifs) crée le skill et le rôle AuditCSV, lance réellement ce rôle, et son worker termine `completed`. Le parent accepte les agrégats depuis le CSV réel ; l'évaluateur indépendant confirme le JSON 12/104, les octets d'entrée préservés et la délégation exécutée avec le rôle demandé. Le parent revient néanmoins sur des créations de skill et ne termine pas ses contrôles : la mission reste `stopped` à 480,00 secondes, après 30 itérations du parent. **Le livrable et le worker sont validés pour ce cas ; la mission globale reste en échec.** Les cinq empreintes de sources du relevé concordent avec cette version publiée. Le modèle est déchargé et les services utilisateur restent arrêtés/désactivés après les essais. Ces observations ne confirment ni une AGI ni une conscience, et n'établissent pas la convergence de toute mission.

### 1.9 Continuité des vérifications et découverte des outils internes

Les journaux de `08e82c1` montrent que la commande de lecture `ls -l` efface les critères déjà vérifiés, et qu'`inspect_tool(create_skill)` échoue parce que l'inspection ne découvre que les scripts Python. Ces défauts concernent la boucle `agi_core` utilisée par les missions du CLI, pas une parité démontrée avec tous les orchestrateurs React.

Après un effet possible, le moteur relit les contrôles purs des critères acquis et conserve seulement ceux dont tous les résultats passent avec les mêmes empreintes. Des octets modifiés invalident donc le critère même si un contrôle de simple présence passe encore. Les autres critères restent à vérifier ; aucune exigence non contrôlée n'est automatiquement satisfaite. Les preuves mêlant des commandes ou sources ne sont pas conservées par ce mécanisme, et aucune commande n'est relancée pour rafraîchir une preuve. Les checkpoints anciens sans empreintes restent acceptés, mais leurs critères sont invalidés après un effet ; une action interrompue conserve ses protections contre le rejeu. Les contrôles purs d'un lot contenant une commande sont aussi relus après les commandes : leur verdict porte sur les fichiers finaux, pas sur une observation faite avant leur modification.

`list_tools` et `inspect_tool` découvrent maintenant les outils internes du protocole et les scripts, avec leurs modes d'appel distincts. Les outils interdits par les permissions et la délégation récursive des workers ne sont pas proposés. `list_skills` fournit les chemins et empreintes actuelles des définitions découvertes ; `verify(kind="skill", name=...)` contrôle une définition existante sans la recréer. Ce contrôle ne prouve ni son exécution ni sa qualité sémantique. Les références observées aux ressources créées/découvertes restent dans le contexte borné du checkpoint ; elles doivent être contrôlées de nouveau pour constituer une preuve actuelle.

Le compromis est une relecture supplémentaire des fichiers après les effets, en échange de critères conservés sans leur attribuer une mutation inconnue. Ce n'est ni une classification heuristique des commandes comme « lecture seule », ni une hausse mesurée de performance du modèle. Les tests logiciels utilisent de vrais fichiers et sous-processus avec réponses LLM substituées ; **167 tests et 56 sous-tests réussissent localement**. Ils couvrent les modifications d'une seule sortie, les octets d'un CSV dont les agrégats restent identiques, les lots mixtes, l'absence de rejeu, les permissions et les définitions réellement sauvegardées.

L'évaluateur indépendant ajoute un quatrième problème, `route-planning` : il doit livrer un trajet de coût minimal sous budget d'énergie, ou prouver l'absence de trajet admissible, depuis un graphe généré par seed et conservé sans modification. Le contrôle énumère les chemins indépendamment du code produit, vérifie les arêtes, les coûts, les types et les octets d'entrée ; les mauvaises solutions sont rejetées dans les tests du contrôleur. Aucun résultat du modèle réel ni confirmation d'AGI n'est déduit de ces seuls tests logiciels.

Les six configurations de la [matrice serveur au commit `276d46f`](https://github.com/juancodepyandc/juan-of-bike-ia-linux/actions/runs/37226267008) réussissent. Le corpus réel de cette version, seed de base `3692879451`, utilise `qwen3-coder:30b` sur CPU avec les options natives vides et le contexte observé de 4096 tokens. La mission CSV termine **`completed` en 337,53 secondes**, après 21 itérations du parent : skill et rôle créés, worker réellement exécuté et accepté, JSON 8/68 juste et octets d'entrée préservés par le contrôle indépendant. C'est une réussite complète de ce cas, sans intervention dans sa boucle.

Les trois autres livrables de ce corpus passent leurs contrôles indépendants, mais leurs missions échouent : optimum 114 trouvé, réparation réussissant 85 cas, et absence de trajet admissible correctement représentée. L'optimisation et le trajet atteignent le délai de 480 secondes ; leurs plans imposent respectivement `run_tool` et `inspect_csv`, outils non demandés et jamais exécutés. La réparation échoue après 249,79 secondes parce que le contexte ne contient plus l'objectif et l'état critique, malgré les six critères vérifiés. Ces échecs globaux restent consignés séparément des livrables corrects et motivent la section suivante. Les cinq empreintes des sources concordent avec la version publiée ; aucun résultat intermédiaire n'est attribué à une correction ultérieure.

### 1.10 Outils obligatoires rattachés à la demande et contexte compact

Le garde des outils obligatoires de la section 1.8 ne doit pas transformer les choix d'implémentation du modèle en exigences de l'utilisateur. Les nouveaux plans conservent comme `required_tools` uniquement les noms d'outils littéralement présents dans la demande originale et déclarés obligatoires par le modèle ; les autres choix sont rendus comme `optional_tools` et ne bloquent plus la fin. La mention seule ne crée pas d'obligation : le modèle doit encore interpréter la demande, notamment une négation. Cette liste n'est donc pas une preuve générale d'interprétation sémantique. Les missions en cours reprises filtrent aussi leurs anciennes obligations ; une mission déjà terminée reste idempotente.

Le schéma du décodage natif limite les outils obligatoires aux noms explicites et permis, et exige la liste vide lorsqu'aucun nom n'est présent. Une demande CSV nommant `create_skill`, `create_agent` et `spawn_agent` conserve ces obligations si son plan les déclare. Les calculs et les vérifications des critères restent nécessaires pour les autres demandes ; retirer un outil facultatif ne marque aucun critère comme satisfait.

Le contexte envoyé au modèle contient l'objectif original une seule fois, intact dans son message utilisateur, et chaque critère exact avec son état de vérification. Lorsque la capacité observée manque, le moteur retire d'abord des éléments anciens de l'historique, du plan et des références aux délégations acceptées. Ces éléments restent dans le checkpoint ; le résumé compte ses omissions. L'objectif, les critères, les obligations d'action, les références aux ressources et les traces des processus interrompus ne sont pas tronqués pour faire tenir la requête. Si cet état critique dépasse encore la capacité, l'échec reste explicite. Aucune hausse fixe du contexte ou option de performance du modèle n'est ajoutée.

Les tests logiciels atteignent **172 réussites et 56 sous-tests**, avec réponses de modèles substituées. Ils vérifient la conservation des noms explicitement déclarés, l'absence d'obligation automatique par mention, le schéma de liste vide et la réduction du contexte sans modification de l'objectif, des critères, des traces d'interruption ou du checkpoint. L'évaluateur consigne désormais aussi le dernier message d'erreur de la mission, distinct de son délai et du verdict indépendant sur le livrable.

Les six configurations de la [matrice serveur au commit `3f5017b`](https://github.com/juancodepyandc/juan-of-bike-ia-linux/actions/runs/37229096450) réussissent. Son corpus réel frais, seed `2472336201`, garde le même modèle CPU, les options natives vides et le contexte de 4096 tokens. Le CSV termine `completed` en 315,74 secondes avec rôle/skill créés, worker exécuté, agrégats 10/268 justes et entrée conservée. La réparation termine `completed` en 375,40 secondes et passe les 85 cas indépendants, sans l'erreur de capacité du corpus précédent. Le trajet livre le bon optimum 17, énergie 23, et préserve l'entrée, mais sa mission reste `stopped` à 480 secondes : lectures et plans se répètent après des contrôles textuels incompatibles avec le JSON formaté.

L'optimisation de ce corpus termine `completed` en 205,90 secondes, mais le contrôle indépendant la classe **en échec** : a=18, b=0 et 162 pièces sont justes, tandis que `consommation=163` copie le budget au lieu du coût réel 162. Les contrôles de clés/types et le relecteur du même modèle approuvent à tort ce calcul. Ce faux positif est conservé ; un statut `completed` et un avis du modèle ne sont pas une preuve de justesse générale. Les cinq empreintes de sources ont été comparées avant la correction suivante et concordent. Le résultat global est deux réussites sur quatre cas, pas une confirmation d'AGI.

### 1.11 Relations numériques sauvegardées et détection de cycles

Le contrôle `json` accepte désormais une liste non vide `expressions`. Chaque expression désigne le JSON sauvegardé sous le nom `data` et peut comparer ses champs, indices et littéraux, calculer +, -, *, /, //, %, et combiner des booléens. Le moteur interprète l'AST sans `eval` : appels, attributs, imports, compréhensions, affectations et puissances sont interdits, même dans une branche qui serait ignorée. La syntaxe entière est validée avant une délégation ; l'évaluation utilise ensuite les valeurs réelles. Un booléen n'est pas un nombre pour l'arithmétique et une valeur simplement non vide n'est pas un verdict booléen. Les expressions sont bornées à 512 nœuds de syntaxe et à la taille de sortie de la politique ; les vérifications complexes restent des commandes explicites.

Les prédicats et leurs résultats apparaissent avec l'observation et l'empreinte du fichier. Ils restent des contrôles purs relus après les effets et avant/après la revue : une modification des octets invalide une ancienne preuve, même si la relation passe encore. Les lots mêlant commandes et prédicats observent les fichiers après les commandes. Le parseur JSON rejette aussi le dépassement numérique exponentiel (`1e999`), en plus de NaN/Infinity et des clés dupliquées. Ces mécanismes vérifient uniquement les expressions fournies ; le choix des formules et des critères reste faillible, et l'optimalité nécessite encore un calcul ou test indépendant. Aucun solveur ou résultat attendu propre au corpus n'est injecté dans le runtime.

Les instructions de mission et de revue distinguent structure et calcul, demandent des relations ou assertions exécutées pour les affirmations quantitatives, des comparaisons JSON indépendantes de l'espacement, et un lot commun pour les critères dépendant de commandes. Ce guidage reste une instruction au modèle, pas une garantie qu'il choisira des preuves suffisantes.

La détection de stagnation compare une fenêtre des 64 dernières signatures distinctes d'actions/résultats avec leurs critères et leur progression de vérification/exécution. Une alternance de lectures identiques est donc détectable ; des octets ou critères vérifiés nouveaux sont des observations nouvelles. Le modèle reçoit un retour explicite et l'événement `stagnation_notice` indique la portée du constat. Après le nombre de répétitions configuré par `stall_attempts`, la mission échoue avec le travail conservé. L'absence de nouvelle observation ne prouve pas l'absence d'effets d'une commande ; ceux-ci ne sont ni rejoués ni annulés automatiquement. La fenêtre se réinitialise lors d'une reprise explicite, qui garde ses protections contre les processus interrompus.

Les contrôles logiciels locaux atteignent **185 tests et 96 sous-tests réussis**, avec réponses LLM substituées et vrais fichiers/processus. Ils reproduisent le coût erroné, varient les paramètres de calcul, rejettent les appels et opérations interdits sans effets, contrôlent les champs absents, débordements, prédicats périmés et lots mixtes, puis distinguent un cycle de lectures d'une modification réelle. L'évaluateur ajoute l'empreinte du nouveau module `json_predicates.py`, soit six fichiers pour ses relevés. Les six configurations de la [matrice serveur du commit `f44b9a1`](https://github.com/juancodepyandc/juan-of-bike-ia-linux/actions/runs/37230928775) réussissent sur Linux/Windows/macOS, Python 3.10/3.13 ; elles ne mesurent pas la qualité du modèle.

Le rejeu réel de l'optimisation en faux positif (seed `2472336201`) termine `completed` en 447,60 secondes avec a=18, b=0, pièces=162 et consommation=162, confirmés indépendamment. Il n'utilise pas les nouveaux prédicats JSON ; ce résultat du correctif complet ne démontre donc pas un effet causal de ce seul contrôle, ni une hausse de vitesse.

Le corpus frais de cette version (seed `2802599050`, même modèle CPU, options natives vides et contexte observé de 4096 tokens) obtient **deux missions réussies sur quatre**. L'optimisation termine en 403,32 secondes avec un optimum confirmé de 60 pièces et une consommation de 80 sur budget 93. Le CSV termine en 213,37 secondes : rôle/skill créés, worker réellement exécuté, JSON 10/-96 juste et octets d'entrée conservés. Le worker et le parent y exécutent effectivement des prédicats JSON comparant les valeurs sauvegardées aux agrégats observés ; cela valide leur intégration native pour ces comparaisons, pas le choix correct de toute formule.

La réparation de ce corpus reste **en échec** après 217,24 secondes et 16 itérations : elle transforme la borne invalide en rejet des intervalles vides, puis relance le test sans réparer la cause. Le contrôleur indépendant échoue aussi. Le trajet livre au contraire le bon chemin, coût minimal 51 et énergie 21 sous budget 25, et préserve l'entrée ; son parent reste **en échec** après 442,56 secondes et 34 itérations, après des créations de compétence inutiles et des lectures répétées. Dans les deux cas, le garde de stagnation arrête la mission avec ses fichiers conservés. Aucun livrable correct ne convertit cet échec global en réussite. Les six empreintes concordent avec la source publiée avant la mise à jour documentaire.

Ces résultats montrent des réussites locales d'exécution/délégation et des limites persistantes de réparation et de convergence. Le modèle produit encore des hashes fictifs pour de nouveaux fichiers et des avis de revue contradictoires ; l'exécution rejette les appels non valides, sans en déduire que tout résultat approuvé est juste. Les priorités restantes sont la réparation d'hypothèses depuis les erreurs observées, la revue des preuves actuelles et la sélection des actions qui servent la demande originale. Les essais n'exercent pas tous les moteurs, le GPU ou un parcours distant complet. Le modèle est déchargé après les essais et les six services utilisateur restent arrêtés/désactivés. **L'AGI, la conscience et la réussite universelle restent non confirmées.**

### 1.12 Reprise diagnostique depuis des observations réelles

La suite des échecs de 1.11 motive une reprise ciblée : le modèle relançait le test d'un code qui rejetait les intervalles vides, et un parent créait des ressources facultatives après la production d'un trajet juste. `agi_core/mission_recovery.py` et `mission_agent.py` ajoutent une proposition diagnostique dans un contexte distinct lorsque le garde de stagnation atteint sa limite. La demande originale, les critères exacts, les obligations d'outils, les ressources connues et les protections des processus interrompus sont conservés. Les fichiers observés sont relus sans effets pour présenter leurs octets actuels ; le déclencheur et la dernière erreur reçoivent la priorité sur l'ancien historique. Les observations omises ou tronquées sont indiquées, et un contexte qui ne peut retenir l'objectif et les obligations échoue explicitement.

Le contrat JSON impose une citation exacte de la demande, des identifiants d'observations effectivement fournis, une hypothèse, une observation attendue et une action autorisée différente du cycle détecté. Une reprise ne peut appeler `set_plan` pour effacer les critères échoués. L'hypothèse reste une donnée faillible, distincte des preuves ; l'action proposée passe par l'exécuteur normal, les permissions, les checkpoints avant effets et les protections contre les replays de processus inconnus. Aucun critère n'est validé par le diagnostic. Une proposition de `finish` exige les contrôles et la revue de fin habituels. Les propositions et observations sont journalisées ; après redémarrage, une proposition enregistrée reste une donnée et n'est pas exécutée automatiquement.

`AURORA_RECOVERY_ATTEMPTS` configure un budget de diagnostic par exécution, de deux appels par défaut, désactivable avec zéro. Un diagnostic invalide consomme ce budget sans exécuter sa proposition ; une reprise explicite renouvelle le budget d'exécution tout en conservant les hypothèses et les protections existantes. Les signatures du cycle restent actives après le diagnostic. Ce budget est une limite de ressources, pas une note de performance ; chaque diagnostic ajoute une inférence et des lectures, et un modèle peut encore proposer une mauvaise réparation. Le parcours touché est la boucle locale des missions du daemon/CLI et de ses workers ; cela n'unifie pas les orchestrateurs natifs/web ou les moteurs médias.

Cette implémentation s'inspire du retour d'expérience mémorisé décrit dans [Reflexion](https://arxiv.org/abs/2303.11366) ; elle n'en reproduit pas les résultats publiés. Les [travaux sur les limites de l'auto-correction](https://arxiv.org/abs/2310.01798) motivent l'usage des erreurs d'exécution et des fichiers actuels plutôt qu'une simple affirmation de réussite du même modèle. Le cadre [Levels of AGI](https://arxiv.org/abs/2311.02462) distingue performance, généralité et autonomie ; l'ajout d'une boucle de réparation ne démontre pas ces trois dimensions ni une conscience. Sources primaires consultées le 4 octobre 2026.

Les validations ajoutées utilisent de vrais fichiers/processus avec propositions LLM substituées : correction d'une borne depuis la trace d'échec, vérification réelle après réparation, conservation de l'entrée, refus de preuves/citations inventées et d'actions interdites, budget explicite, non-rejeu des processus interrompus, convergence depuis un livrable vérifié, bornage du contexte et conservation d'une proposition au redémarrage sans exécution automatique. La première suite locale atteint **195 tests et 101 sous-tests réussis**. L'évaluateur relève désormais les huit empreintes de ses sources, la politique de ressources effective et les tentatives/propositions diagnostiques. Les résultats 2/4 de 1.11 appartiennent à la version précédente.

Les six configurations de la [matrice du commit `6d583a7`](https://github.com/juancodepyandc/juan-of-bike-ia-linux/actions/runs/37237747783) réussissent. Son rejeu natif de la réparation (seed de base `2802599050`, CPU, `qwen3-coder:30b`, options `{}`, délai 600 secondes, contexte observé 4096) reste **en échec global** après 394,40 secondes et 21 itérations, sans diagnostic déclenché. Le code produit passe pourtant les 85 cas indépendants. La revue a d'abord renvoyé une approbation accompagnée d'issues, rejetée comme contradictoire ; une réponse ultérieure de 2063 tokens a réduit le budget calculé de contexte à 4608 caractères, insuffisant pour le protocole complet et l'état critique. Les huit empreintes sont contrôlées avant les modifications suivantes ; ce résultat reste celui de `6d583a7`.

La correction suivante remplace uniquement les explications redondantes du protocole par une version compacte quand le contexte mesuré ne peut plus contenir le protocole complet. La demande originale, les critères/obligations, références de ressources et protections restent intacts ; le protocole complet demeure dans le checkpoint. Les instructions compactes conservent la hiérarchie demande/données, les vrais calculs et tests, les règles de délégation/vérification/revue et le non-rejeu des processus inconnus. Les schémas exacts restent dans le décodage et l'exécuteur. Si même cette représentation ne tient pas, l'arrêt explicite reste requis. `model_metrics.protocol_variant` indique la version effectivement utilisée ; aucun paramètre Ollama n'est modifié. Le schéma de revue sépare aussi une branche approuvée avec `unmet=[]`/`issues=[]` et une branche rejetée avec ces deux listes non vides ; les citations et identifiants sont encore validés à l'exécution, sans convertir un verdict contradictoire en approbation. Les nouveaux tests conservent le refus de verdicts ou preuves fictifs et vérifient la compaction sans perte d'objectif/critères. La suite complète de cette correction atteint **197 tests et 101 sous-tests réussis** ; les six configurations de sa [matrice logicielle](https://github.com/juancodepyandc/juan-of-bike-ia-linux/actions/runs/37238566003) passent. Son corpus natif est décrit en 1.13.

### 1.13 Contrôle final généré depuis la demande et les entrées

Le corpus natif frais de `ae34aae` (seed `1725827347`, quatre missions, CPU `qwen3-coder:30b`, options `{}`, contexte observé 4096, délai 600 secondes par mission) obtient **une réussite globale sur quatre**. L'optimisation termine en 326,40 secondes avec un optimum confirmé de 96 pièces, consommation 120 sous budget 122. Le CSV termine à tort `completed` en 278,52 secondes avec `rows=6,sum=122`, tandis que les données réelles donnent une somme de 139 : le worker a omis la première donnée, le parent a corrigé le nombre de lignes mais conservé la mauvaise somme, puis la revue a approuvé ce faux résultat. Le contrôleur indépendant rejette ce cas malgré le rôle/skill créés, le worker effectivement terminé et l'entrée intacte. La réparation livre du code qui passe 85 cas indépendants, mais reste `stopped` au délai après 54 itérations et deux diagnostics. Ceux-ci proposent notamment une hypothèse de tri erronée alors que le code trie déjà ses intervalles ; aucune validité de schéma ne prouve la justesse d'une hypothèse. Le trajet échoue en 329,62 secondes, après deux diagnostics et sans `route.json`. Les huit empreintes sont confirmées avant les modifications suivantes. La [matrice logicielle de `ae34aae`](https://github.com/juancodepyandc/juan-of-bike-ia-linux/actions/runs/37238566003) réussit dans ses six configurations ; elle ne contredit pas ces échecs de modèle.

Ce faux positif motive un contrôle supplémentaire à la proposition de fin, dans `mission_agent.py`. Un contexte séparé du même modèle reçoit la demande originale, les critères exacts, les obligations/outils exécutés, les références de ressources et les chemins/empreintes observés. Il ne reçoit ni le résultat annoncé par l'agent, ni ses valeurs attendues ou verdicts. Le modèle doit proposer un lot `verify` couvrant tous les critères et les exigences originales, avec des calculs depuis les entrées : `csv_json` pour les agrégats CSV/JSON, des assertions exécutées pour le code ou l'optimisation, des relations sauvegardées pour les contraintes. Ce générateur reste faillible ; il ne constitue ni un modèle indépendant ni une preuve sémantique universelle.

Les contrats et permissions sont validés avant exécution ; le lot passe par la boucle normale, son checkpoint avant effets et les mêmes protections contre les commandes interrompues. Un diagnostic de contrôle ne valide aucun critère. Un échec exécuté retire les preuves du groupe concerné et fournit les valeurs réellement attendues/observées au parent, qui doit réparer puis vérifier. La revue de conclusion et les relectures des fichiers restent obligatoires. Les contrôles purs peuvent être réutilisés seulement avec des vérifications fraîches et les mêmes empreintes ; les contrôles de commandes ne sont pas rejoués pour tester le cache et ne valent que pour une fin sans action intermédiaire. Une reprise après redémarrage ne récupère pas automatiquement la proposition d'action locale.

`AURORA_REQUEST_AUDIT=1` active ce contrôle par défaut ; `0` est une désactivation explicite pour comparer coût et qualité. La politique effective figure dans les résultats d'évaluation. Le compromis est une inférence et des contrôles réels supplémentaires lors d'une nouvelle proposition de livraison. Les chemins concernés sont les missions locales du daemon/CLI et leurs workers, sans unification implicite avec les orchestrateurs UI ou médias. Les tests anciens qui isolent les autres contrats désactivent explicitement ce générateur supplémentaire ; les tests `test_request_audit.py` l'activent et exécutent réellement ses vérifications. Ils reproduisent le faux positif CSV, sa réfutation et sa réparation, le rejet des contrôles incomplets/interdits, le non-rejeu d'un processus interrompu, les empreintes périmées et la réutilisation sans replay de commandes. Les citations de diagnostics/revues doivent aussi comporter au moins un caractère alphanumérique : une ponctuation seule, observée dans un diagnostic de trajet, ne constitue plus une citation acceptée. Cela ne prouve pas la pertinence de toute autre citation.

La suite de ce contrôle atteint **206 tests et 107 sous-tests réussis**, avec réponses LLM substituées. Les six configurations de la [matrice logicielle de `482ea74`](https://github.com/juancodepyandc/juan-of-bike-ia-linux/actions/runs/37240829482) passent. Son rejeu CSV natif sur les mêmes données reste **en échec global** : arrêt au délai de 600 secondes, parent à 7 itérations, JSON numérique 6/139 correct et entrée intacte, mais aucun worker accepté comme terminé. Le worker avait corrigé la somme avant le premier contrôle séparé ; ce dernier a ensuite choisi `row_count` et `value` comme clés attendues malgré le JSON sauvegardé `rows` et `sum`, provoquant des échecs de format répétés. Ce rejeu ne prouve donc pas une correction de la somme causée par le contrôle séparé. Les huit empreintes sont confirmées avant la correction suivante.

Le contrôle reçoit désormais aussi les clés et types des JSON réellement relus et les noms des colonnes CSV, sans transmettre leurs valeurs dans ces métadonnées au générateur. Les noms imposés par la demande restent prioritaires ; quand la demande déléguée n'en impose pas, les noms observés permettent d'éviter une invention de schéma. Les relectures sont bornées et les schémas tronqués/inaccessibles sont signalés. Les tests vérifient explicitement cette information structurelle et l'absence des sommes annoncées ou attendues dans les champs du contexte de leur fixture. Les labels de critères restent fournis par l'agent et peuvent eux-mêmes contenir des hypothèses ; ce contexte n'est donc pas une garantie d'absence de tout biais.

La [matrice de `bf60e43`](https://github.com/juancodepyandc/juan-of-bike-ia-linux/actions/runs/37241835941) passe ses six configurations. Un diagnostic natif ciblé, depuis un état d'échec préparé et réellement exécuté, corrige `solution.py` en une action en 60,83 secondes ; le test auparavant échoué et les 85 cas indépendants passent, avec le fichier de test conservé. Il s'agit d'un test de composant, pas d'une mission autonome entière ni d'une preuve de déclenchement automatique. Le rejeu CSV complet de cette version reste au contraire **arrêté au délai de 600 secondes**, parent à 42 itérations, avec 6/139 correct, entrée intacte et worker accepté comme terminé. Le contrôleur indépendant passe, mais la mission globale échoue. Le générateur de contrôle confond encore une colonne d'entrée et une clé de sortie malgré les métadonnées de schéma. Les huit empreintes de ces essais sont confirmées avant les modifications suivantes.

Pour les objets de statistiques constitués d'entiers, `mission_protocol.audit_response_schema` spécialise maintenant les branches CSV/JSON depuis les champs observés : cible et clé du nombre de lignes imposées par branche, autres clés de sortie requises comme sommes, sans noms de champs prédéfinis ni nombres attendus. Le schéma respecte une limite explicite de caractères ; les cas trop volumineux gardent le décodage ordinaire et le contrôle préalable. Celui-ci rejette toute proposition CSV/JSON dont les clés calculées ne correspondent pas au JSON observé, avant les effets et sans transformer ce défaut de proposition en demande de renommer un résultat correct. Les défauts de format vis-à-vis de la demande se testent séparément avec un contrôle de clés JSON ; les schémas riches utilisent des assertions exécutées. Les vérifications du parent hors de ce générateur conservent leurs contrats génériques. Les tests ajoutés rejettent un nom inventé sans toucher l'artefact et contrôlent la présence des branches natives fondées sur les champs réels.

La suite de `c9be414` atteint **207 tests et 107 sous-tests réussis** en 8,70 secondes, avec réponses LLM substituées et effets fichiers/processus réels. Les six configurations de sa [matrice logicielle](https://github.com/juancodepyandc/juan-of-bike-ia-linux/actions/runs/37243341341) passent sur Linux, macOS et Windows, Python 3.10 et 3.13. Elles vérifient ces contrats logiciels ; elles ne certifient ni les générations locales sur ces trois systèmes, ni tous les moteurs médias.

Le rejeu CSV natif de `c9be414`, sur les mêmes données et avec le même modèle/options/contexte, termine `completed` en 393,29 secondes et 19 itérations du parent. Le JSON 6/139 est correct, l'entrée intacte et le rôle/skill demandés créés. Le worker a effectivement terminé, mais le `spawn_agent` a utilisé `agent=""` plutôt que le rôle `AuditCSV` demandé : le contrôleur indépendant classe donc la mission **en échec global**. Son champ `worker_completed=false` signifie ici que le contrat de délégation avec ce rôle n'est pas rempli, pas qu'aucun worker n'a fini. Les audits séparés du worker et du parent passent leurs contrôles de structure/existence/empreinte ; ils ne testent ni cette identité d'exécution ni le recalcul numérique et n'utilisent pas les branches CSV spécialisées. La justesse numérique observée ne prouve donc pas que ces audits suffisent pour une autre mission. L'écart entre le statut `completed` et le contrat demandé reste une limite de validation sémantique, conservée dans les traces.

Un essai natif distinct de composant utilise des données fraîches, une somme préparée volontairement fausse et des noms de colonnes/champs différents (`amount`, `records`, `total`). Le générateur choisit effectivement la branche CSV/JSON spécialisée ; son exécution recalcule les agrégats depuis l'entrée et rejette la somme fausse en 21,59 secondes, avec les deux fichiers inchangés. Ce contrôle valide le décodage natif et la réfutation sur ce cas préparé ; ce n'est ni une réparation autonome ni une garantie que le générateur choisit ces contrôles dans toute mission. Les huit empreintes des deux essais correspondent à `c9be414`. Les preuves restent privées dans les journaux et JSON d'évaluation ; les versions antérieures ne sont pas agrégées en un score de cette version. Après les essais, les modèles Ollama sont déchargés, aucun contrôleur d'évaluation ne reste lancé, les ports 3001/3002 sont fermés et les six services Aurora restent arrêtés/désactivés. Le worktree temporaire propre de cette reprise est supprimé ; les modifications préexistantes du worktree 3D sont conservées. **L'AGI, la conscience et la réussite universelle ne sont pas confirmées.**

### 1.14 Preuve d'utilisation effective d'un rôle délégué

L'échec natif de `c9be414` en 1.13 expose un manque concret : un rôle existait, un worker générique avait fini et les audits de définition/structure passaient, mais ce worker n'avait pas utilisé le rôle demandé. Le contrôle `verify(kind="delegation", agent=nom)` consulte maintenant les observations réelles des exécutions de `spawn_agent`. Il exige le nom exact, des workers tous terminés et les contrôles d'acceptation du parent effectivement réussis à la fin de cette exécution. Les tâches exactes et l'identifiant d'exécution peuvent aussi être imposés. `kind="agent"` reste une preuve de définition uniquement. Cette preuve de délégation est historique ; elle ne démontre ni la justesse sémantique du rapport ni la validité actuelle des livrables, qui nécessitent leurs propres contrôles.

Chaque exécution enregistrée reçoit un identifiant, le rôle effectivement passé, les tâches, statuts et empreintes des contrôles d'acceptation. Les 64 observations les plus récentes sont conservées dans le checkpoint. Une réutilisation de délégation pure garde l'identifiant original et ne crée pas une nouvelle preuve de travail. Les contrôles de preuve lisent ces données sans lancer de worker ou rejouer ses commandes. Les anciens checkpoints peuvent fournir une observation depuis leurs vrais résultats d'outil encore présents ; une définition de rôle, une affirmation sauvegardée dans un fichier ou une issue de worker inconnue ne vaut pas un résultat réussi. Un contrôle d'exécution de délégation ne peut servir de contrôle d'acceptation de la même délégation avant son lancement : il se demande ensuite avec `verify`.

L'audit distinct reçoit ces métadonnées d'exécution, sans sommes annoncées ni valeurs attendues ; les omissions dues au budget de contexte sont signalées. Le protocole et l'audit demandent le nom exact du rôle spécifié dans la demande, et un contrôle d'exécution plutôt qu'une simple existence pour cette obligation. La revue de fin reçoit aussi ces observations réelles. L'identifiant aléatoire d'une nouvelle exécution n'est pas considéré comme une progression par le détecteur de stagnation. Le compromis est un peu plus de stockage et de contexte ; aucune inférence supplémentaire systématique n'est ajoutée. Le chemin concerné reste la boucle locale de missions et ses workers, utilisée par le daemon/CLI ; les orchestrateurs web/médias ne sont pas unifiés par ce contrôle.

Les tests ciblés emploient les vrais workers de cette boucle, la vraie lecture du rôle et des fichiers/processus réels, avec réponses LLM substituées. Ils distinguent définition, worker générique et worker nommé ; rejettent un rôle/tâche/identifiant incorrect, une exécution échouée et un contrôle circulaire sans effets ; conservent la preuve à travers SQLite et une réutilisation sans replay ; puis reproduisent un audit qui réfute le mauvais rôle avant d'accepter son exécution réelle. La suite complète locale de `3be75a5` passe **215 tests et 107 sous-tests** en 8,64 secondes, ainsi que les six configurations de sa [matrice logicielle](https://github.com/juancodepyandc/juan-of-bike-ia-linux/actions/runs/37266246938). L'évaluateur conserve les observations de délégation et le dernier audit, et distingue désormais `any_worker_completed` de `requested_role_worker_completed` sans modifier le critère global de réussite.

Son rejeu CSV natif (même seed `1725827347`, CPU `qwen3-coder:30b`, options `{}`, contexte 4096) reste **en échec global** après 554,40 secondes et 27 itérations du parent. Cette fois, le JSON 6/139 est juste, l'entrée intacte, le rôle/skill créés et des workers nommés `AuditCSV` effectivement terminés avec une acceptation du parent réussie. Le contrôle indépendant passe. L'audit natif du parent choisit et réussit effectivement un contrôle `delegation`; les workers emploient aussi des contrôles de recalcul CSV/JSON. Pourtant, aucun avis de revue du parent n'est atteint : il repart vers des lectures/créations/délégations, puis le garde de stagnation arrête la mission, malgré tous ses critères et outils requis vérifiés. Les huit empreintes sont confirmées avant la correction suivante. Le passage de ces contrôles de composants ne convertit pas cet échec global en réussite.

### 1.15 Transition vers la revue et évaluation d'une règle inconnue

Quand une mission avec critères a vérifié tous ses critères, exécuté ses outils obligatoires et vérifié après ses derniers effets, sans action/processus en cours ni gap de revue, le décodage de la prochaine réponse native propose uniquement `finish`. C'est une transition vers la proposition de conclusion, pas une approbation : audit distinct, contrôles des fichiers actuels, revue originale et seconde revalidation restent obligatoires. Une revue rejetée conserve un marqueur dans le checkpoint et rend les outils de travail disponibles pour réparer ; une vérification réussie de tous les critères dans un nouveau lot retire ce marqueur. Des critères manquants, obligations non exécutées, effets non vérifiés et demandes sans critères gardent le protocole de travail. `model_metrics.execution_phase` distingue travail et proposition de conclusion. Aucune commande ou conclusion n'est rejouée automatiquement au redémarrage, et les permissions restent identiques.

Les tests de transport HTTP contrôlent le schéma transmis au moteur selon ces états. Un test avec fichiers et SQLite réels expose une mauvaise valeur ayant passé un simple contrôle de présence : la revue la rejette, le marqueur persiste, la boucle de mission répare et vérifie le contenu exact, puis la conclusion est proposée à nouveau. Les réponses LLM y sont substituées. Cette transition réduit les actions facultatives après les preuves planifiées ; elle ne rend pas suffisants des critères incomplets ou des contrôles sémantiques faibles.

L'évaluateur ajoute `rule-discovery`, cinquième famille après les quatre cas existants, dont les indices de seed restent identiques. Une rotation/miroir et une permutation de cinq couleurs sont tirées depuis la seed ; trois paires de grilles déterminent une règle unique dans cette famille explicitement déclarée. La mission doit déduire cette règle, écrire une fonction `solve(grid)` et produire les résultats de quatre grilles visibles. Le contrôleur teste ensuite 24 autres grilles non fournies au modèle, la non-mutation et la conservation de l'entrée/des livrables pendant les tests. Une table des seuls exemples et un solveur qui modifie son entrée sont rejetés. Les paramètres secrets et sorties cachées restent dans la mémoire de l'évaluateur jusqu'au contrôle ; le shell hôte n'est toujours pas une isolation contre toute introspection. Les neuf sources de runtime/évaluation sont désormais empreintées.

Ce cas synthétique examine une acquisition de règle et un transfert dans une famille finie connue. Il n'est pas un test officiel ARC, une comparaison calibrée aux humains ou une certification AGI. Les principes de [mesure de l'acquisition de compétences](https://arxiv.org/abs/1911.01547) et de [généralisation d'ARC Prize](https://arcprize.org/arc-agi) motivent la distinction entre varier des paramètres et varier des problèmes ; aucun score de ces travaux n'est attribué à Aurora. La suite locale de cette seconde correction passe **221 tests et 118 sous-tests** en 9,04 secondes, avec réponses LLM substituées et effets réels. Les six configurations de la [matrice logicielle de `47ed5c2`](https://github.com/juancodepyandc/juan-of-bike-ia-linux/actions/runs/37267772123) réussissent. Le solveur du test de grilles ne reçoit jamais les réponses cachées dans son stdin : seules les entrées entrent dans son processus, et le contrôleur parent compare ses sorties aux réponses conservées en mémoire.

Le corpus natif de ce commit, seed de base `1427009`, utilise réellement `qwen3-coder:30b` sur CPU, options `{}`, contexte observé 4096 et délai de 600 secondes par cas. Ses neuf empreintes de sources sont confirmées après la fin, avant l'intégration suivante. Il produit **une seule réussite globale sur cinq missions** :

| Cas | Contrôle indépendant | Statut global | Durée |
|---|---|---|---|
| Optimisation | Réussi : 60 pièces, 108 unités | `completed`, réussi | 166,43 s |
| CSV / rôle nommé | Réussi : 5 lignes, somme 163, entrée intacte, worker nommé accepté | `stopped`, délai dépassé | 600,01 s |
| Réparation de code | Réussi : 85 cas fonctionnels et non-mutation | `stopped`, délai dépassé | 600,03 s |
| Graphe contraint | Échoué : le chemin vaut réellement coût 47 / énergie 54, budget 17 ; optimum 12 / 1 | `failed`, stagnation | 232,32 s |
| Règle de grilles | Livrables absents ; aucun test caché exécuté | `failed`, stagnation | 100,98 s |

La réparation exécute neuf commandes de tests, toutes échouées à cause notamment de valeurs attendues inventées : l'union `[-3,0)` et `[1,4)` vaut 6, pas 7 ; un intervalle vide ne doit pas lever `ValueError`. Les 85 cas du contrôleur indépendant passent sur la fonction sauvegardée, sans rendre la mission achevée. Le graphe ne lance aucun calcul Python ; les seuls contrôles de clés et de non-négativité ne prouvent ni les sommes du chemin ni l'optimalité. Les grilles répètent lectures/plans et proposent un rôle CSV hors sujet. Le registre de rôles est partagé entre les cas et expose effectivement la définition CSV précédente comme contexte consultatif ; chaque mission possède un nouvel agent et historique. Cette exposition est établie, sa causalité dans l'erreur du modèle ne l'est pas. Les dernières propositions de reprise du graphe et des grilles sont rejetées avant effets pour absence de citation littérale non vide de la demande originale.

Ces résultats restent privés dans `~/maintenance-agi-2026-10-05/fresh-corpus-phase-rule`. Ils concernent la boucle locale, sans bridge/tunnel, GPU ou validation de tous les modules. Un livrable juste avec une mission arrêtée n'est pas une réussite autonome complète. **Une AGI réelle, une conscience et une réussite universelle ne sont pas établies.**

Une relecture indépendante ultérieure renforce le contrôleur de grilles : la fonction livrée doit aussi réussir les trois exemples d'apprentissage et les quatre entrées publiques, séparément des prédictions JSON sauvegardées. Les 24 anciennes grilles cachées restent identiques ; quatre grilles supplémentaires de tailles `1×11`, `13×1`, `8×9` et `9×8` étendent les dimensions effectivement contrôlées, sans prouver toute taille possible. Les instantanés sérialisés sont pris avant l'exécution du solveur et vérifiés après chaque appel puis après le lot ; modifier les helpers `copy.deepcopy` ou `json.dumps` ne contourne plus ces cas de non-mutation. Le contrôleur compile les octets de `solver.py` au lieu de pouvoir importer un ancien `.pyc` valide par taille/date. Les résultats attendus restent comparés dans le parent, et le stdin du solveur ne contient que des entrées. Ce durcissement ne fournit pas d'isolation OS contre une introspection hostile. Les résultats natifs précédents restent ceux de `47ed5c2`, distincts de cette nouvelle version du contrôleur.

Le contrôleur de réparation compile lui aussi les octets de `solution.py` observés avant le test, avec un module Python enregistré normalement pour conserver notamment la compatibilité des annotations `dataclass`. Le parent compare les valeurs et exceptions aux calculs indépendants, vérifie les arguments après chaque appel puis après le lot, et refuse une source modifiée pendant l'évaluation. Un ancien `.pyc` correct avec une source actuelle incorrecte de même taille/date, une mutation masquée par un patch de `copy.deepcopy`, une mutation différée d'arguments conservés et une réécriture de source sont reproduits et rejetés. Ces contrôles ne garantissent toujours pas une isolation OS ni la conservation de chaque fichier sans contrôle spécifique.

### 1.16 Portée des preuves dans les workers

Le nouveau corpus de 1.15 expose une contamination des critères : pour la tâche enfant « vérifier le nombre de lignes et la somme », le worker copie notamment le critère du parent « la délégation est effectuée avec succès ». Son audit exige alors un contrôle `delegation` de sa propre exécution, avant qu'il puisse retourner. Cette preuve appartient au parent après son retour. Le cas CSV finit avec un livrable numérique correct et un worker nommé accepté, mais atteint le délai de 600 secondes sans conclusion globale ; les traces des contrôles circulaires restent conservées.

Les contextes des workers gardent désormais les fichiers/champs/paramètres de leurs contrôles d'acceptation, mais retirent les labels de critères du parent. Le worker doit définir des critères pour sa demande déléguée. Les schémas natifs de ses actions, de son audit et de son diagnostic de stagnation excluent les preuves de délégation ; la proposition de diagnostic et l'exécuteur rejettent aussi ces contrôles hors de leur portée, avant les autres effets du lot. Une proposition d'audit hors de cette portée est rejetée sans effets et peut être corrigée dans les tentatives bornées existantes ; les rejets répétés épuisent ce budget sans approbation. Le parent conserve le contrôle de rôle effectivement utilisé, y compris dans son diagnostic. Les contrôles de sortie du parent ne sont pas affaiblis, ses labels restent intacts et les contraintes de workspace/permissions/reprise demeurent. Ce changement n'ajoute aucun appel de modèle systématique et réduit des obligations étrangères à la tâche enfant, sans prouver le choix de tout critère sémantique.

Des tests de vrais workers avec réponses LLM substituées vérifient le retrait des labels et la conservation des mappings CSV/JSON, le maintien des critères du parent, le filtrage des schémas et le rejet d'un contrôle circulaire sans lancement de la commande du même lot. Ils vérifient aussi le rejet puis la correction d'un audit hors portée, l'épuisement borné des rejets, une proposition de reprise incorrecte suivie d'une véritable réparation avec commande et la compatibilité du contrôle de délégation parent. Les tests ciblés passent **72 tests et 38 sous-tests** en 1,68 seconde dans le worktree isolé. Après intégration des contrôleurs relus, la suite locale de `40c16a3` passe **238 tests et 122 sous-tests** en 9,45 secondes. Sa CI expose un défaut de fixture sous Windows : une écriture texte ajoute CRLF, donnant 164 octets au lieu des 161 requis pour reproduire un cache de même taille/date. `d27fc24` écrit ces fixtures en octets UTF-8 exacts et prouve l'ancien import avant le rejet du contrôleur ; ses six configurations [Linux/Windows/macOS, Python 3.10/3.13](https://github.com/juancodepyandc/juan-of-bike-ia-linux/actions/runs/37276570030) passent. Ce commit ne modifie aucune des neuf sources de runtime/évaluation.

Le rejeu CSV natif de `40c16a3`, seed de cas `1427010`, même modèle/options/délai, reste arrêté à **600,00 secondes** avec un résultat indépendant réussi : 5 lignes, somme 163, entrée intacte, rôle/skill créés et worker nommé accepté. Les critères parent étrangers à la tâche enfant ne sont plus copiés. Un autre blocage apparaît : le worker demande `keys=["rows"]` puis `keys=["sum"]` pour un objet contenant les deux clés ; les expressions numériques passent, mais chaque ensemble de clés reste incorrect. La sémantique exacte était documentée dans le protocole complet, mais son échec ne donnait pas la raison du sous-contrôle et le protocole compact ne la rappelait pas. Ses reprises avec une citation paraphrasée sont aussi rejetées. Les neuf sources restent identiques après le test, y compris pendant le commit de fixtures. Les preuves privées restent dans `~/maintenance-agi-2026-10-05/scoped-worker-regression-csv`.

La correction `fa5409f` conserve l'ensemble exact et ajoute `keys_result` : statut, clés demandées/observées/manquantes/inattendues et raison explicite. Le protocole compact, le protocole complet et les descriptions natives précisent que des champs supplémentaires échouent même si les expressions passent ; une vérification d'expressions seules peut omettre `keys` lorsqu'elle ne prétend pas contrôler le format entier. Les vérifications du format complet imposées par la demande restent nécessaires. Six tests supplémentaires reproduisent le sous-ensemble incorrect avec une expression vraie, les clés complètes dans un autre ordre, les objets avec clés manquantes/supplémentaires, les valeurs non objets, les arguments malformés et la conjonction des contrôles. La suite intégrée passe **244 tests et 137 sous-tests** en 9,58 secondes avec modèles substitués. Les six configurations de sa [matrice logicielle Linux/Windows/macOS et Python 3.10/3.13](https://github.com/juancodepyandc/juan-of-bike-ia-linux/actions/runs/37277316504) réussissent.

Son dernier rejeu CSV natif, même seed de cas `1427010`, reste **en échec global et indépendant** à 600,00 secondes et 15 itérations du parent : le fichier contient `rows=6, sum=163`, alors que les données comportent 5 lignes et une somme de 163. L'entrée est intacte et les définitions du rôle/skill existent ; aucun worker ne termine et aucune délégation n'est acceptée. La première délégation échoue après 390,79 secondes ; la suivante est interrompue au délai. Le modèle confond lignes du fichier et lignes de données, emploie des arguments `awk` avec apostrophes shell littérales puis un découpage par virgule incompatible avec les libellés cités, et vise aussi un fichier/format inventé. Les contrôles CSV rejettent effectivement ce format. Ses reprises sont rejetées pour une citation incorrecte de la demande, avant effets. Le parent vérifie une simple constante incorrecte qu'il vient d'écrire, sans atteindre un audit distinct ni une revue finale. **Le nouveau `keys_result` n'est pas exercé dans ce rejeu : aucun gain natif ne lui est attribué.**

Les neuf empreintes concordent avant/après ce dernier essai et avec les sources publiées/testées de `fa5409f`. Les résultats restent privés dans `~/maintenance-agi-2026-10-05/json-key-diagnostics-regression-csv`. Les résultats des différentes versions ne sont pas agrégés en un score AGI. Après les essais, les six unités Aurora sont observées inactives/désactivées, les ports 3001/3002 fermés et Ollama sans modèle résident ; le service Ollama système reste actif. Le CLI et le dépôt live restent aux commits précédemment validés, et les six modifications locales du worktree 3D sont conservées. Les seuls worktrees de cette intervention et leurs projections accidentelles sont retirés. Les exports Markdown concordent ; les 38 écarts de l'inventaire historique restent signalés, sans remplacement automatique de ses empreintes. **Une AGI réelle, une conscience subjective, tous les modules et une réussite universelle ne sont pas confirmés.**

### 1.17 Réparation du parcours 3D et des timeouts du 5 octobre

Les erreurs signalées sont « ComfyUI a quitté pendant le démarrage » dans le module 3D natif (axolotl) et « timeout on reading data from socket » dans le CLI (Natsu Dragneel avec un fusil). Les processus lancés à 09:05 UTC conservaient l'ancien code, indépendamment des unités systemd inactives. Après vérification des trois missions toutes terminales et d'Ollama sans modèle résident, ces processus et leur superviseur ont été arrêtés puis remplacés par les unités bridge/daemon. Elles répondent désormais localement ; une requête doctor authentifiée avec le vrai client CLI répond aussi via le tunnel existant. Cela ne valide ni une mission SSE publique complète ni le Mac de l'utilisateur.

Les routes 3D et quatre helpers de mouvement résolvent leurs scripts depuis `WORKSPACE`, et le worker distant fait de même. La livraison utilise le `final_mesh` du résultat réussi du run courant dans son dossier isolé, avec contrôle des symlinks et des composants du chemin. Elle lit le JSON final multiligne après les messages de progression ; les sorties scène portent aussi `schema` et `run_id`. Un GLB ancien ou un dossier déjà présent ne devient pas la réussite d'une nouvelle invocation.

Le bridge conserve un journal ComfyUI borné à 16 Kio, son code de sortie et la raison du démarrage dans `/api/comfyui/start` et le diagnostic de statut. Le shell natif restitue la fin du journal de sa tentative, sans reprendre une erreur ancienne ; son processus propre est arrêté si le délai de démarrage expire. `runtimeEnsureService` et le runtime géré n'acceptent plus `running=false` comme un service activé. Le module 3D contrôle les moteurs avant les chargements coûteux, démarre ComfyUI lorsqu'il doit réellement synthétiser une référence et inscrit aussi les services activés tard dans son nettoyage. Une image fournie ne nécessite pas les poids FLUX du pack. Cela n'unifie pas toute la préparation des parcours Blender/photogrammétrie avec le pipeline Python.

`aurora_3d_pipeline.py --check-runtime` renvoie un JSON compact avec les moteurs, leurs interpréteurs, leur disponibilité et leurs erreurs, sans prompt ni chargement de poids ; l'inspection réussie retourne le code zéro même si `ok=false`. TRELLIS et Hunyuan sont sondés dans leurs Python d'exécution avec imports et initialisation CUDA. Hunyuan accepte `AURORA_HUNYUAN_PY`. La branche neuronale indisponible échoue avant la synthèse de références ; les références, le réemploi et les branches géométriques gardent leurs conditions propres. Un personnage ne devient pas automatiquement un mannequin procédural ; l'ancien secours Lincoln exige `AURORA_HISTORICAL_PERSON_FALLBACK=1`. Le miroir Python `route_test` est absent de ce checkout : les branches procédurales/photogrammétriques testées avec routeur substitué ne prouvent pas leur sélection automatique par le routeur réel.

Le défaut de modèle du bridge respecte un modèle explicite installé et conserve les choix par requête. En automatique, les poids déclarés supérieurs à RAM totale + VRAM NVIDIA observées sont écartés. Ce filtre grossier n'est ni une mesure de mémoire résidente ni une garantie de capacité/latence. Le doctor réutilise ses mesures, expose RAM totale/disponible, VRAM, tailles et modèle effectif ; son verdict de pont prêt reste distinct de GPU/ComfyUI prêts. Le CLI donne au doctor son budget HTTP de 30 secondes, distingue les phases/types de timeout, conserve les sorties partielles de workers et termine `generate-3d` avec un code non nul à l'échec. Le flux SSE reprend seulement les GET depuis le dernier événement complet, sans répétition des POST. Le gateway précise qu'un timeout vient d'Ollama et indique le modèle et la phase avant/après réponse ; sa limite native de 300 secondes entre blocs reste configurable et n'est pas augmentée globalement.

Validation locale : **749 tests CLI réussis** (18 ignorés, 5 sous-tests), **295 tests serveur/Auto-RL réussis** (161 sous-tests), quatre cas du véritable corps du hook runtime avec dépendances React/services substituées, un test Rust des journaux, types TypeScript, build web, compilation native Linux et banc de conformance existant. Les cas 3D utilisent des processus/fichiers temporaires ou des moteurs substitués. Un premier essai de fixture a révélé le mauvais dossier du worker et appelé accidentellement le script réel ; ses processus ont été arrêtés, aucun livrable généré n'a été observé, et une garde de test refuse désormais tout script hors du dossier temporaire. Ce n'est pas une génération validée.

Le démarrage réel de ComfyUI corrigé échoue en environ trois secondes avec `process_exited`, code 1 et **`No CUDA GPUs are available`** transmis par l'API. Torch ComfyUI 2.11.0+cu128 voit zéro GPU ; la sonde des deux moteurs rapporte CUDA indisponible. Le noyau actif `7.0.0-34-generic` n'a toujours pas son module NVIDIA, et `sudo` exige le mot de passe utilisateur. La génération neuronale réelle des deux demandes reste donc non validée. La réparation ciblée des paquets NVIDIA a été simulée (16 mises à jour, 2 nouveaux paquets, aucune suppression, pas de nouveau noyau), sans exécution privilégiée.

Les preuves détaillées restent privées dans `~/maintenance-3d-runtime-2026-10-05`. L'override utilisateur `aurora-bridge.service.d/40-runtime-local.conf` conserve le bridge sur localhost et utilise `AURORA_BRIDGE_SYNC_TUNNEL=0`, `AURORA_BRIDGE_BACKGROUND_PRELOAD=0`, `AURORA_BRIDGE_NO_WATCH=1` pour cette relance ; les deux premières options gardent leur ancien défaut en production. Aucun nouveau tunnel ou Gist n'a été publié par cette intervention. Poids, environnements, données et les six modifications préexistantes du worktree 3D sont conservés.

### 1.18 Reprise du 6 octobre 2026 : contrôles actuels et checkpoint logiciel

La lecture, l'écriture d'un fichier temporaire et l'exécution de commandes sont réellement vérifiées dans cette session ; l'erreur `bwrap: loopback: Failed RTM_NEWADDR` ne se reproduit pas. Les modifications préexistantes sont conservées. Avant les nouveaux changements, **769 tests CLI et 302 tests serveur/Auto-RL** passent de nouveau le 6 octobre ; ces résultats actuels sont distincts des résultats historiques du 5 octobre et des essais de modèles.

Les trois routes restantes `motion-intent`, `custom-motion` et `auto-motion-bake` résolvent désormais leurs cinq chemins de classificateur/baker depuis `WORKSPACE/python-services`. Un processus baker sortant en erreur ne peut plus annoncer une animation réussie. Une réponse native réelle du classificateur était `{"fan_pwm": {...}}`, inutilisable par son normalisateur ; le format natif Ollama contraint maintenant les champs `category`, `confidence` et `rationale`, sans supprimer les blocs de mouvement extensibles. Le modèle explicite est transmis aux trois routes ; sans modèle explicite, `motion-intent` laisse le script sélectionner son modèle disponible.

Les essais réels emploient `qwen3-coder:30b` sur CPU et Blender installé : les trois routes répondent en local et via le tunnel existant, le classificateur choisit `fan_pwm` avec confiance 0,95, et les deux bakers produisent chacun un GLB de 2 464 octets avec une animation sur un rotor géométrique de test. La génération automatique passe de 988 à 2 464 octets. Les téléchargements locaux et publics ont la même empreinte que les fichiers produits. Cela vérifie ce rotor et ces primitives, **pas** un personnage animé ni la conformité universelle des mouvements. Les essais précédents en repli regex conservaient correctement l'original pour une confiance nulle.

La synthèse Kokoro et la transcription Whisper fonctionnent réellement sur CPU en local et via le tunnel : la phrase synthétisée « Bonjour. Aurora fonctionne en local. » est transcrite « Bonjour, Aurora fonctionne en local. ». Deux synthèses différentes reproduisent une erreur de livraison : la même URL renvoyait la plus récente, remplaçant le premier résultat. Chaque nouvelle synthèse reçoit désormais un nom unique et une URL vers son propre WAV, confinée au dossier voix ; l'ancien accès sans paramètre reste compatible. Le contrôle réel après correction conserve le premier SHA-256 après la seconde synthèse. STT utilise aussi un dossier temporaire absolu et isolé par requête, nettoyé après lecture. Les moteurs des tests unitaires de ces contrats restent substitués, distincts de ces essais réels.

Le chat avec le modèle réel renvoie `AURORA_OK` en local et via le tunnel. Une demande à un modèle inexistant terminait auparavant sans aucun événement ; elle émet désormais une erreur explicite, ainsi qu'un flux Ollama interrompu sans marqueur final. La réponse amont est fermée. Le premier essai interrompu par notre relance du bridge est exclu des preuves de conversation réussie. Deux profils navigateur isolés envoient aussi une vraie demande depuis le formulaire de conversation au même modèle ; la réponse `AURORA_UI_OK` est enregistrée et affichée sans erreur JavaScript, en 3,58 secondes localement et 1,85 seconde publiquement, depuis l’ouverture de la page avec modèle déjà chaud. Ce cas très court ne mesure pas les performances des longues conversations.

Un checkpoint réel de mission révèle que le protocole complet laisse seulement 494 caractères pour le dernier résultat d'outil de 832 caractères. Le compacteur privilégie désormais son protocole compact pour conserver les deux derniers messages lorsque la capacité observée l'exige, avant de retirer les éléments consultatifs. Sur ce même checkpoint, les 832 caractères sont conservés, sans modifier l'objectif ni les critères. Le protocole compact conserve aussi le chemin exact de livraison de la mission. Les premiers essais CSV/JSON ont calculé la bonne sortie, mais répété des inspections sans livraison complète ; ils ont été arrêtés et ne sont pas déclarés réussis. Cette mesure de contexte ne prouve pas une amélioration générale de la qualité ni une réussite AGI. Un essai ultérieur de fichier `checkpoint.txt` termine à tort `completed` après 523,5 secondes : le contenu est correct, mais le fichier reste hors du répertoire Delivery et aucun transfert n’est reçu. Les mémoires rappelées contiennent des chemins temporaires d’anciennes missions effectivement recopiés par le modèle. Le superviseur transmet désormais ce rappel comme données historiques dans un message séparé, après l’objectif original, uniquement dans le budget restant après les observations récentes. Il ne les incorpore plus aux instructions système. Les chemins workspace/Delivery actuels restent explicites dans l’état obligatoire et les contextes de vérification/revue. Les mémoires persistantes sont conservées ; les consignes des workers restent séparées de ce rappel. Après cette correction, le nouvel essai écrit le fichier dans le bon dossier Delivery et exécute l’assertion demandée ; sa fin échoue néanmoins à 248,5 secondes, car le vérificateur séparé omet un critère dans ses trois propositions. Pour plusieurs critères, son décodage impose désormais un objet avec chaque critère comme clé obligatoire et une liste non vide de contrôles. Le serveur valide ces groupes puis les transforme en contrôles ordinaires avant toute exécution ; les gros schémas conservent la borne et le contrôle de couverture à l’exécution. Ce format ne garantit pas la justesse sémantique des contrôles. La reprise réussit réellement en 89,31 secondes avec le CLI installé : statut `completed`, réception de `checkpoint.txt`, 10 octets exacts `AURORA_OK\n`, empreinte concordante et entrée CSV conservée. Le premier watcher privé avait utilisé un mauvais champ de curseur et relu d’anciens événements ; son résultat est exclu. La commande installée `jobia missions watch` a utilisé le vrai curseur de reprise.

Le tunnel conserve son adresse et son processus existants. Les diagnostics authentifiés et téléchargements passent depuis cette machine par l'URL HTTPS publique ; les diagnostics CLI sans clé sont refusés avec 401. Une vraie connexion SSE locale reprend après redémarrage du bridge au curseur observé, sans répéter l'acceptation POST. Cloudflare [maintient l'absence de support SSE des Quick Tunnels](https://developers.cloudflare.com/tunnel/get-started/quick-tunnels/) (consulté le 6 octobre). Le serveur ajoute donc `GET /api/cli/mission/<id>/events`, avec curseur `Last-Event-ID`, lots de 256 événements et attente bornée à 20 secondes. Le CLI choisit automatiquement ce suivi JSON pour les hôtes `*.trycloudflare.com`, conserve les GET SSE ailleurs et refuse les trous de séquence ou les fins sans événement terminal. Ce suivi ne relance aucun outil ni POST et n'apporte pas de garantie de disponibilité du tunnel temporaire. Le chat POST et les flux frontend restent à distinguer de ce transport durable de mission. Les premiers essais publics terminés utilisaient encore la copie CLI installée avant le correctif, donc SSE : un premier événement observé à 153,38 secondes ne prouve pas le nouveau transport JSON. Après réinstallation, le SHA-256 du `bridge.py` installé correspond au dépôt et `mission_poll` est présent. Une mission neuve via le vrai client installé et le tunnel public termine en 231.34 secondes, avec premier événement à 0.352 seconde, 388 GET JSON réussis, assertion Python réelle et téléchargement exact des 10 octets attendus. Les durées de missions différentes, parfois mises en attente par le daemon, ne constituent pas un benchmark comparatif des modèles. Le CLI installé suit aussi effectivement une délégation publique par ces GET.

Une délégation publique réelle termine en 229,74 secondes. Le worker exécute `inspect_runtime`, `list_files` et `read_file`, lit `AGENT_OK`, termine `completed` et passe les contrôles du parent. L’entrée est inchangée et le workspace ne contient que `input.txt`. Le modèle a aussi créé un rôle enregistré `worker` (`dyn_9b0289a9e37e`) : il est conservé, et aucun rôle existant n’a été remplacé. **Cet essai prouve l’exécution de l’agent et la conservation du workspace, pas l’absence de tout effet hors du workspace** : le registre global a reçu cet ajout. Le jugement de fin du modèle ne démontre pas le respect universel de toutes les contraintes.

Le noyau actif reste `7.0.0-34-generic` : le module NVIDIA installé est celui de `7.0.0-31-generic`, `nvidia-smi` échoue et les sondes locales TRELLIS/Hunyuan ne voient aucun GPU CUDA. Le vrai démarrage ComfyUI échoue avec code 1 et `No CUDA GPUs are available`, transmis par l'API. Le moteur image est réellement invoqué et échoue immédiatement car ComfyUI refuse la connexion, sans image livrée. Les générations neuronales axolotl/Natsu et la qualité des modèles GPU restent non validées. `--check-runtime` en mode automatique voit par ailleurs un service Meshy configuré joignable ; cette readiness distante n'est pas une génération locale ni une validation des moteurs CUDA. Aucun crédit de génération externe n'est consommé pour ces contrôles.

`sudo -n true` exige le mot de passe de l'utilisateur. La commande préparée est `sudo apt-get --no-remove install linux-modules-nvidia-595-open-7.0.0-34-generic nvidia-driver-595-open`. La simulation actuelle prévoit 16 mises à jour et 7 nouveaux paquets, dont un noyau, sans suppression ; elle diffère de la simulation historique du 5 octobre. Aucun paquet privilégié ni réglage de protection n'est modifié par cette session.

Validation logicielle actuelle : **778 tests CLI** (18 ignorés, 5 sous-tests) et **322 tests serveur/Auto-RL** (190 sous-tests), types TypeScript, build web, quatre tests du hook runtime avec dépendances substituées, test Rust des journaux et banc de conformance. Le binaire Linux et le paquet Debian amd64 2.0.0 sont reconstruits ; un lancement du binaire reste vivant jusqu'à l'arrêt de l'essai sous Xvfb. Les pages web locale et publique rendent l'interface sans erreur JavaScript dans des profils navigateur isolés ; cela ne démontre pas tous les parcours interactifs natifs. L'installateur CLI réel réussit ; une installation neuve isolée passe `pip check`. La [matrice serveur au commit `6b5fd0e`](https://github.com/juancodepyandc/juan-of-bike-ia-linux/actions/runs/37434382150) passe ses six configurations après le correctif du format de vérification ; une fixture Windows qui traduisait LF en CRLF est corrigée en écriture d’octets exacts. La [matrice CLI au commit `f138f02`](https://github.com/juancodepyandc/aurora-remote-cli/actions/runs/37432418249) passe aussi ses six configurations. Les premiers passages serveur révèlent une dépendance HTTP absente, une assertion de chemin temporaire non canonique sur macOS et l’import du contrôleur Linux sur Windows. La dépendance CI et le test de chemin sont corrigés ; le bridge charge le contrôleur uniquement sous Linux et expose une indisponibilité explicite ailleurs. L'environnement CLI préexistant a un conflit facultatif OpenCV 5/NumPy 1.26, conservé et signalé sans mise à niveau globale. Les fichiers détaillés, checkpoints, sources de tests et journaux restent privés dans `~/maintenance-aurora-2026-10-06`. L'inventaire de septembre conserve ses écarts documentés et n'est pas approuvé par remplacement aveugle de ses empreintes.

### 1.19 Après redémarrage, 6 octobre, puis reprise du 7 octobre 2026

L'accès local est réellement vérifié les deux jours par lecture, écriture temporaire et exécution. Le noyau actif est `7.0.0-38-generic`, avec NVIDIA 595.91.07 et la RTX 5070 Ti reconnue. Le Python ComfyUI, Torch 2.11.0+cu128, exécute un calcul CUDA réel ; les sondes TRELLIS et Hunyuan voient aussi CUDA et leurs imports, sans charger leurs poids. Les limites GPU de la section 1.18 décrivent l'état **avant** redémarrage. Aucune ancienne commande administrateur pour le noyau 34 n'est rejouée.

Le checkpoint essentiel est dans `~/maintenance-aurora-2026-10-06/post-reboot-1123/checkpoint-essential.json`. Les formulaires web local et public affichent exactement `AURORA_WEB_OK`, sans erreur JavaScript observée, avec `qwen3-coder:30b`. L'application native réelle sur le bureau reçoit une demande par son champ et son bouton avec AT-SPI et affiche exactement `AURORA_NATIVE_OK` ; elle utilise `qwen3-vl:8b` et la conversation préexistante, conservée. Ce parcours prend 109,78 secondes : son contexte et son orchestration diffèrent des petits essais web et ne constituent pas une comparaison de performance contrôlée.

La commande installée `jobia connect --server ...` échouait avec un mauvais nom d'argument. Elle est corrigée ; l'échec d'enregistrement retourne un code non nul. Elle ouvre le chat automatiquement seulement dans un terminal interactif, avec choix explicite `--interactive` / `--no-interactive`. `jobia mission --permissions ...` choisit un niveau pour cette mission sans modifier la configuration sauvegardée `SAFE`. La copie installée est mise à jour avec `pip install --no-deps --no-build-isolation .`, sans toucher aux dépendances partagées. Le commit CLI `5cce9f2` est publié ; **783 tests CLI** passent, avec 18 ignorés et 5 sous-tests. Sa [matrice CI](https://github.com/juancodepyandc/aurora-remote-cli/actions/runs/37444292751) réussit.

Une mission locale via la commande installée et une mission publique via son véritable client terminent `completed`, avec réception de `checkpoint.txt`, exactement 10 octets `AURORA_OK\n` et SHA-256 `ac701401efb5d16cc099c5a2954ba8d88e725134cecf3c81be04eadef281e29c`. Le suivi public utilise 115 GET JSON, avec premier événement à 0,485 seconde ; l'entrée CSV reste identique. L'essai initial d'écriture en SAFE, arrêté par l'opérateur, est exclu. Les contrôles publics partent de ce PC, sans essai d'un Mac externe. L'adresse courante vient de `tunnel.txt` et doit être recontrôlée.

Le lanceur réutilise Ollama, ComfyUI, Vite, bridge/daemon prêts, le tunnel Aurora vérifié et le watcher existant. Les services supervisés en cours de démarrage sont attendus par leur protocole ; leurs limites et missions sont conservées. Une unité ComfyUI existante est privilégiée pour garder ses plafonds mémoire. Un verrou sérialise les lanceurs coopérants sans rester hérité par leurs enfants. Le tunnel est identifié par son argv et son propriétaire ; les anciens `pkill` globaux sont supprimés. Le vérificateur public exige le JSON `ok=true`, `service=aurora-bridge`, et rejette un simple HTTP 200 étranger. Les empreintes de sources et d'artefacts évitent de reconstruire un build inchangé ; un build échoué empêche l'ouverture d'un ancien binaire. L'application native déjà ouverte est réutilisée. Une relance réelle conserve PID et URL, en 0,85 seconde, avec cache établi. Ce constat ne garantit pas tous les gestionnaires de services et toutes les courses possibles.

Les **330 tests serveur/Auto-RL**, les types TypeScript, les builds web/natif et le banc de conformance passent. La [matrice serveur du commit `07bd057`](https://github.com/juancodepyandc/juan-of-bike-ia-linux/actions/runs/37590024958) réussit ses six configurations. Le 7 octobre, bridge, daemon, ComfyUI, Vite, binaire natif et tunnel sont toujours actifs. Les modifications du lanceur restées locales pendant l'interruption sont conservées. Le fichier CLI non suivi `reprise` conserve son empreinte initiale. Modèles, environnements, données et secrets sont préservés. Les écarts historiques de l'inventaire de septembre restent signalés ; les empreintes ne sont pas remplacées pour masquer les alertes.

Deux générations **réelles** FLUX.2 GGUF Q4_K_M, encodeur Mistral fp8 et VAE FLUX.2, terminent : axolotl 1024², seed 42, 28 pas, environ 235 secondes ; Natsu avec un fusil 1216×832, seed 43, 28 pas, environ 217 secondes. Les PNG et métadonnées restent dans les dossiers `generated-axolotl` et `generated-natsu` du checkpoint privé. L'inspection visuelle reconnaît les sujets ; elle relève aussi un défaut : le directeur de prompt ajoute un ciel à Natsu malgré la demande de fond blanc. La conformité complète, la reconstruction 3D et une compréhension générale ne sont donc pas annoncées à partir de ces fichiers. La reprise du 7 octobre poursuit ces contrôles ; ses preuves sont dans `~/maintenance-aurora-2026-10-07`.

Le directeur Python est ensuite corrigé : un fond uni explicitement demandé prime sur le décor des styles, l'anime générique n'ajoute plus Ghibli/Shinkai, un sujet en pied reçoit un cadrage portrait sauf ratio horizontal explicite, et une catégorie forcée dirige réellement le prompt. Le template de prop 3D conserve désormais le sujet au lieu d'un repli qui le perdait. Le classement distingue un personnage de son arme. Ces contrats déterministes reconnaissent certaines formulations françaises/anglaises ; ils ne sont pas un analyseur sémantique universel. **338 tests serveur/Auto-RL** passent, avec 193 sous-tests. Une nouvelle génération réelle de Natsu, seed 43, 832×1216, 28 pas, termine en environ 219 secondes côté ComfyUI. L'inspection du PNG confirme fond blanc, corps entier et fusil tenu à deux mains ; les critères et l'empreinte sont dans `image-prompt-real-proof.json`. Le prompt et le format changent ensemble, sans comparaison causale isolée. Ce correctif touche le moteur Python des missions ; les workflows du formulaire Image ont leur propre construction de prompt et ne sont pas validés par cette seule exécution. La QA du manifeste reste `MEASURED_NOT_EVALUATED`, sans certification sémantique automatique.

La [CI du commit `ac7f742`](https://github.com/juancodepyandc/juan-of-bike-ia-linux/actions/runs/37591945570) réussit les six configurations après correction d'une lecture UTF-8 dans le nouveau test image et d'un délai réseau de fixture trop court sous Windows. Les assertions sur les interruptions Ollama restent exigées.

Les choix de modèles principal et vision ont désormais un mode automatique ou manuel persisté. Le choix explicite dans les réglages reste manuel après détection du matériel, récupération de la liste Ollama et redémarrage ; l'option Automatique réactive la sélection existante. La migration du store de 8 vers 9 préserve les autres champs et considère conservativement les anciens choix différents des valeurs par défaut comme manuels ; un ancien choix explicite égal à la valeur par défaut est indiscernable d'un ancien automatisme. Quatre tests sur le store Zustand réel passent et les types TypeScript sont vérifiés. Le formulaire local, avec clics réels et profil isolé, conserve le choix après rechargement. L'essai V4 révèle aussi que le bouton flottant d'aide recouvre Paramètres : l'aide rejoint le dock, et celui-ci peut défiler en hauteur réduite. Le bundle public et le binaire natif doivent être reconstruits et effectivement chargés pour observer ces modifications ; un processus déjà ouvert garde son ancien bundle.

Le cache de build web tient aussi compte de HEAD et de la branche, car Vite les intègre dans l'interface. Le changement de commit invalide donc le cache même si les sources frontend ne changent pas ; le bundle reconstruit invalide ensuite le cache natif. Cela coûte une reconstruction après un commit documentaire, mais évite d'annoncer une ancienne identité de build comme courante.

Les formulaires local et public conservent effectivement un modèle manuel après migration et rechargement, puis reviennent à la sélection automatique, sans erreur JavaScript observée. Le binaire natif reconstruit est ensuite réellement chargé : son empreinte est celle du fichier sur disque, les messages précédents sont conservés et un clic souris sur Paramètres ouvre les sélecteurs principal/vision. Les preuves sont `local-model-preferences-proof.json`, `public-model-preferences-proof.json` et `native-settings-proof.json` dans le dossier privé du 7 octobre. La [CI `39912b5`](https://github.com/juancodepyandc/juan-of-bike-ia-linux/actions/runs/37592708143) réussit ses six configurations.

Les essais vocaux du 7 octobre produisent deux WAV distincts par parcours et conservent le premier contenu après la seconde synthèse, en local et publiquement. Kokoro retourne `ff_siwis`, 24 kHz mono ; Whisper transcrit la phrase synthétisée mais écrit « voie locale » pour « voix locale ». Le service et le transport sont observés, **la transcription exacte échoue** sur cet homophone. Aucun microphone ni haut-parleur n'est validé par cette boucle TTS→STT ; `voice-proof.json` conserve ces distinctions.

La génération TRELLIS réelle depuis l'ancienne référence frontale axolotl produit un maillage en `1536_cascade`, environ 1,89 million de faces, avec les textures natives. Les vues de géométrie montrent un volume reconnaissable et des irrégularités au dos/appendices ; le verdict final est encore attendu pendant la réparation des bords. Cette reconstruction mono-vue ne prouve pas quatre pattes et une queue entièrement fidèles. Elle révèle une erreur de type sur certains chemins texte avant sauvegarde de réparation et une répétition possible du rebouchage. La réparation est unifiée autour d'une sauvegarde privée et d'une restauration atomique sur échec, timeout ou augmentation des bords ; le juge ne répète plus une tentative déjà effectuée par le pipeline. Les sauvegardes restent récupérables si la restauration échoue. Le processus long signale sa phase sans prolonger son délai et exige aussi le code de sortie Blender. Les tests d'injection de panne vérifient les octets conservés, sans valider la qualité neuronale. **346 tests serveur/Auto-RL** passent après ces changements.

Un essai de chemin optimal inédit par le client installé via HTTPS calcule initialement un résultat puis répète des vérifications et scripts ; il n'est pas encore compté comme réussi. Le prompt compact ne rappelait pas le traitement des obligations conditionnelles, contrairement au prompt complet. Il rappelle désormais l'implication logique, les types JSON et la préservation d'un résultat correct pendant la correction des preuves/livraisons. Une exécution après chargement de cette version reste nécessaire ; une modification du texte système ne certifie pas à elle seule la compréhension. Pour les images, un animal « full body » n'impose plus automatiquement un cadrage de personnage debout, et un fond uni ne force plus l'intégralité du sujet malgré un portrait rapproché.

Le checkpoint demandé le 7 octobre conserve les parcours essentiels déjà observés : conversations dans le natif et les formulaires local/public, missions simples par le client installé avec livraison vérifiée localement et via suivi JSON public, voix localement/publiquement et images FLUX.2 sur CUDA. Les contrôles de santé local/public et le doctor distant sont refaits ; aucun succès complexe n'est déduit de cette disponibilité. Le natif chargé reste le build `39912b5`, dont l'empreinte et l'historique ont été contrôlés ; aucun changement frontend n'a suivi ces essais.

Les trois essais complexes sous l'ancien daemon échouent à terminer/livrer (chemin admissible, chemin impossible et correction de code). Un nouvel essai avec 16 384 tokens effectivement observés et protocole complet échoue aussi après des vérifications répétées ; l'essai suivant est arrêté explicitement pour appliquer le correctif. Ces cas restent exclus des réussites. Le contexte devient un choix explicite par mission, `jobia mission --context-tokens 16384`, conservé dans SQLite, la reprise, les workers et les revues ; sans option, les réglages natifs/globaux restent utilisés. Le CLI installé correspond au dépôt et **788 tests CLI** passent, 18 ignorés. Ce contexte accru consomme davantage de mémoire et ne garantit pas le raisonnement.

Le nouveau décodage utilise `exact_keys` pour la totalité des champs JSON ; `keys` reste un alias strict pour les anciens contrôles et checkpoints. Des champs inattendus restent un échec : aucun prédicat n'est supprimé pour rendre une vérification positive. Les échecs récents restent visibles sous forme de diagnostics bornés dans l'état d'exécution. Les obligations conditionnelles sont également rappelées au juge et au générateur de contrôles. Une nouvelle évaluation aveugle après chargement de cette version reste à effectuer.

Le premier pipeline TRELLIS termine en échec de porte finale : Blender dépasse 1 800 secondes dans le remplissage des trous. Un diagnostic sur copie localise l'import/fusion à environ 15 secondes, puis le blocage dans `fill_holes`. La sélection préalable de petites boucles fermées simples permet ensuite une réparation Blender réelle, protégée par sauvegarde, en environ 71 secondes : 125 393 → 116 529 bords ouverts. Les grandes ouvertures et embranchements restent intacts ; le maillage reste **non étanche**, sa fidélité complète et sa livraison 3D finale restent non validées. Les originaux et copies privées sont conservés. Les réparations du rig utilisent aussi la sauvegarde protectrice.

Les routes de vidéo vocale utilisaient une variable `app` absente ; elles utilisent désormais le contexte Flask courant. Une vidéo TTS reçoit une copie et une URL par synthèse, même si le moteur renvoie un fichier de cache réutilisé. Les tests HTTP utilisent des fixtures et prouvent la stabilité/confination des fichiers, **pas le fonctionnement de SadTalker**, dont le script attendu manque dans cet environnement. Les générations vocales réelles précédentes restent distinctes de ces tests.

**355 tests serveur/Auto-RL** passent, avec 202 sous-tests, après ces derniers correctifs. Les preuves du checkpoint courant sont dans `~/maintenance-aurora-2026-10-07/checkpoint-reprise.json`. La reprise suivante doit commencer par relire cet état, vérifier les services et différences Git, puis évaluer les contrats de vérification sur de nouvelles missions. La compréhension générale, toutes les générations 3D et l'absence universelle de bugs ne sont pas établies.

### 1.20 Relance du 9 octobre 2026 et récupération de l'adresse CLI

Sur le noyau `7.0.0-38-generic`, `nvidia-smi` répond avec le pilote 595.91.07 et la RTX 5070 Ti (16 Gio). Les cinq unités bridge, daemon, ComfyUI, viewer et modèles audités sont relancées ; le lanceur reconstruit le web et le natif, ouvre un nouveau Quick Tunnel et publie son adresse dans `aurora-live/main`. Le natif est ouvert. Bridge, daemon et ComfyUI ne présentent aucun redémarrage automatique pendant ces contrôles. Ces observations ne constituent pas un test de redémarrage physique ni une preuve de stabilité du firmware. L'utilisateur ne dispose pas du titre de la fenêtre demandant de démarrer sans daemon, redémarrer ou fermer ; son application d'origine et la cause de l'alerte UEFI restent inconnues. Les journaux consultés ne permettent pas de les attribuer à Aurora.

Le défaut reproduit est une adresse de tunnel périmée dans le CLI. `Bridge.doctor()` récupère désormais l'adresse publiée lorsque le tunnel enregistré échoue en connexion/timeout ou renvoie 502/503/504/530. Il vérifie le diagnostic authentifié du nouveau serveur avant de mémoriser et utiliser son adresse. Une URL explicite, une variable d'environnement ou un refus d'authentification ne déclenche pas cette récupération. Les POST et les flux d'une mission déjà acceptée ne sont pas déplacés ni rejoués ; la relance doit se faire avant l'acceptation. Le compromis est une découverte GitHub et un diagnostic HTTP supplémentaires en cas de panne. Une absence de publication ou une panne du nouveau serveur conserve l'échec initial.

Le correctif CLI est publié sur `main` au commit `350dae0`. Ses **27 tests ciblés**, dont six nouveaux cas de récupération, passent aussi sur une copie du code publié sans les brouillons locaux. Le workspace complet passe **824 tests CLI** (18 ignorés, cinq sous-tests) et **388 tests serveur/Auto-RL** (206 sous-tests) ; ces totaux incluent des modifications locales préexistantes conservées et ne doivent pas être attribués intégralement au commit publié. Le CLI installé est mis à jour depuis la copie publiée. Un essai de son vrai exécutable, avec une configuration temporaire contenant l'ancien tunnel, réussit le doctor distant et enregistre exactement la nouvelle adresse GitHub, sans afficher sa clé. La mission locale avec `qwen3-coder:30b`, contexte 8192 effectivement observé sur GPU, termine en 91,14 secondes : le client reçoit `checkpoint.txt` avec les octets exacts `AURORA_OK\n` et les octets d'entrée restent intacts. La même mission publique par HTTPS et suivi JSON termine en 71,97 secondes, avec le même contenu reçu et entrée préservée. Ces deux tâches simples ne prouvent pas la réussite des missions complexes ni des générations média. Les preuves privées sont dans `~/maintenance-aurora-2026-10-09`.

Mistral Large 4 est en preview API depuis le 6 octobre ; [la documentation Mistral](https://docs.mistral.ai/models/mistral-large-4-0) annonce 1,05 billion de paramètres totaux, 52 milliards actifs et sorties structurées/appels d'outils. [L'annonce officielle](https://mistral.ai/news/mistral-large-4/) prévoit les poids pour fin octobre. Les paramètres actifs ne réduisent pas le stockage des poids totaux : à quatre bits, les seuls poids représenteraient environ 525 Go décimaux, avant métadonnées et mémoire d'exécution. Cette estimation le rend inadapté aux 32 Go de RAM et 16 Go de VRAM observés ici. Aucun remplacement local ni appel API payant n'est effectué. Pour les missions de code, ML4 reste un candidat à comparer par API sur les mêmes demandes, avec justesse des livrables, permissions, reprise, coût et latence mesurés ; les benchmarks du fournisseur ne prouvent pas un gain dans Aurora. Les moteurs image/3D/voix ne sont pas remplacés par ce modèle de compréhension multimodale.

### 1.21 Variantes 3D et préparation d'un assemblage imprimable

Contrat initial et observations du 9 octobre ; les évolutions du 10 octobre sont décrites en section 1.22.

Le panneau **Versions 3D / Assemblage** de `ModelView` prépare un maillage existant ou importé, sans changer les modèles ni relancer une génération. La variante **Géométrie pure** exporte STL et GLB sans texture, à une plus grande dimension explicitement choisie en millimètres. La variante **Texture** conserve le GLB original octet pour octet, avec ses ressources embarquées, animations et unités ; elle ne crée aucune texture absente et n'applique pas la taille du formulaire. Un fichier texturé original et une géométrie statique mesurée restent donc deux livrables distincts.

La variante **Assemblage** utilise des intersections/différences de volumes avec `manifold3d`, dans un sous-processus CPU indépendant. Les coupes sont planes, sur un seul axe X/Y/Z par export, à des positions choisies ou réparties selon le volume utile. Elles ne reposent pas sur le clustering heuristique d'animation de `mesh_part_split.py`. Chaque jonction reçoit deux pions cylindriques séparés et leurs logements appariés. Le contrôle exige un volume source fermé/orienté, conserve le volume lors de la découpe, vérifie chaque pièce fermée et connectée, l'enveloppe de paroi autour des logements, l'absence d'interférence volumique pion/pièce et les dimensions dans l'orientation imprimée déclarée. Les maillages ouverts, pièces détachées par une coupe, raccords trop fins et dépassements du volume sont refusés explicitement. Ce parcours ne répare pas automatiquement une reconstruction neuronale défectueuse et ne calcule pas la résistance d'une pièce mécanique.

Le ZIP contient géométrie complète, STL par pièce et pion, `assembled.glb`, `exploded.glb`, `assembly.json` et les instructions. Le manifeste conserve le profil effectif, empreinte de la source, dimensions, coupes, coordonnées des raccords, diamètres, jeux et translations d'impression vers assemblage. STL/manifeste utilisent des millimètres ; les GLB générés utilisent des mètres conformément à glTF. Les vues assemblée/éclatée distinguent les pièces par couleur et incluent les pions. Le cadrage du viewer tient compte du champ de vision et du ratio pour montrer entièrement les petits modèles. Les valeurs de jeu sont **radiales** ; le diamètre de logement est donc le diamètre du pion plus deux fois le jeu, avec un dégagement axial des extrémités. Ces tests numériques ne certifient ni l'ajustement réellement imprimé, ni retrait, supports, orientation optimale, épaisseur globale ou tenue mécanique.

Les profils imprimante sont nommés, sauvegardés dans le stockage du navigateur/appareil, sélectionnables, supprimables et importables/exportables en JSON. Ils conservent procédé FDM/résine, volume X/Y/Z, marge, diamètre et profondeur des pions, jeu et paroi locale. Une machine/matière/réglage peut avoir son propre profil ; le dernier profil enregistré sélectionné est retrouvé. Les valeurs initiales sont illustratives et doivent être renseignées/calibrées ; aucune imprimante réelle n'est déduite. Le lien de recherche ouvre une recherche de fiche constructeur : il ne constitue pas une extraction automatique ni une validation de spécifications fabricant. Le profil effectivement utilisé est aussi conservé dans chaque ZIP.

`POST /api/3d/engineering` reçoit le fichier et les paramètres ; `GET /api/3d/engineering/<job_id>` suit le résultat et `.../download` livre le ZIP avec son empreinte SHA-256. Le garde existant exige une clé autorisée pour ces routes depuis le tunnel ; les jobs distinguent leurs identifiants de credential. Le panneau distant permet de fournir la clé pour cet export sans l'enregistrer. Les limites sont un export CPU à la fois, 120 Mo d'entrée, deux millions de triangles, 16 pièces, 180 secondes serveur et 100 reçus retenus sur une journée. Les reçus de jobs résident en mémoire : un redémarrage du bridge interrompt le suivi ; les packages déjà écrits restent sur disque, sans promesse de reprise automatique. Les nouveaux jobs ne modifient pas les sources importées. `jobia export3d fichier.stl --variant assembly --size-mm 120 --axis x --cut-mm 60 --profile printer-profile.json --output assembly.zip` utilise le même service et ne publie le fichier local qu'après vérification de son SHA-256 ; une destination existante est préservée.

Validation observée sur des maillages réellement découpés : **22 tests moteur/API**, avec un véritable sous-processus d'export, trois axes, jeux, volumes enlevés, coordonnées/unités, coupes multiples, limites, sources préservées, isolation des reçus et refus des maillages ouverts. **Trois tests CLI** contrôlent transfert, empreinte et destination préservée. Les tests ciblés du CLI sont aussi rejoués sur la copie publiable sans les brouillons locaux : 30 réussites avec les contrats de récupération du tunnel. Le workspace complet passe **827 tests CLI** (18 ignorés, cinq sous-tests) et **410 tests serveur/Auto-RL** (206 sous-tests), incluant les changements locaux préexistants conservés. Les types et builds web/natif passent. Un vrai navigateur local importe un maillage, sauvegarde/change/retrouve deux profils, télécharge les trois variantes, vérifie le ZIP et les octets du GLB original, et charge la vue assemblée, sans erreur JavaScript observée. Le vrai bridge reçoit un STL et livre deux pièces/deux pions via son sous-processus. Le CLI installé livre également ce ZIP par HTTPS avec SHA-256 vérifié. Une interface publique authentifiée importe/sauvegarde le profil JSON et reçoit les mêmes deux pièces/deux pions. Les requêtes publiques sans clé sont refusées avec 403. Après vérification d’un brouillon natif vide et de l’absence de génération active, le binaire mis à jour est rouvert ; AT-SPI constate les trois variantes visibles dans son module 3D. Les fixtures ne sont pas une nouvelle génération neuronale ni une impression physique. Les CI des commits publiés réussissent chacune sur les six configurations : [serveur d8bd1ed](https://github.com/juancodepyandc/juan-of-bike-ia-linux/actions/runs/37986522314) et [CLI ebaf86d](https://github.com/juancodepyandc/aurora-remote-cli/actions/runs/37986518544). Preuves privées : `~/maintenance-aurora-2026-10-09/engineering-proof`.

### 1.22 Viewer d’assemblage depuis le CLI et raccords contraints (10 octobre)

Le CLI ouvre désormais le navigateur après livraison et vérification SHA-256 d’un assemblage : `jobia export3d modele.glb --variant assembly --profile imprimante.json --size-mm 120 --axis x --cut-mm 60 --viewer textured --output assemblage.zip`. `--viewer colors`, par défaut, présente la géométrie assemblée avec une couleur distincte par pièce ; `--viewer textured` présente l’éclaté avec matériaux/UV du maillage existant. `--no-open` lance le viewer et affiche son URL sans ouvrir le navigateur. `jobia view3d assemblage.zip --viewer textured` rouvre le même livrable sans bridge, nouvelle découpe ou inférence. Un maillage sans matériaux texturés permet la vue par couleurs ; une demande explicite de texture absente est refusée, tout en conservant l’archive livrée.

Le ZIP embarque `viewer.html` et un sous-ensemble Three.js sous licence MIT, avec provenance/version et licence. Le serveur Python du CLI sert exclusivement les ressources du ZIP sur un port libre de `127.0.0.1`, sans extraction ni lecture d’autres fichiers ; les chemins ambigus, hôtes externes, archives corrompues et volumes décompressés supérieurs à 512 Mo sont refusés. Le démarrage utilise le fichier Python installé directement, publie son reçu atomiquement et conserve un diagnostic en cas d’échec ; l’écoute locale évite toute résolution DNS inverse. Il expire après 30 minutes sans requête ; une page visible envoie un heartbeat. Aucune clé serveur n’est transmise au viewer. Ses ressources sont locales et sa politique limite les connexions à l’origine locale et aux ressources embarquées blob/data. Le panneau web/natif ouvre le même viewer depuis les assets du package. Il offre curseur d’éclatement continu, bascule couleurs/textures, masquage et sélection par pièce/pion, cotes et repères de raccords, zones protégées, recadrage et capture PNG. Les données du manifeste sont insérées comme texte.

Les coupes restent planes et sur un axe par opération, avec un maximum de 15 plans. Les branches d’une coupe sont maintenant séparées en volumes fermés indépendants, au maximum 64 pièces et 63 interfaces. Le graphe des contacts identifie chaque interface réelle : chacune reçoit une paire de raccords et une source connectée ne peut produire une pièce laissée sans jonction. Les volumes source sont conservés avant les logements. Chaque interface compare jusqu’à 81 positions échantillonnées ; elle choisit la plus grande séparation **parmi les paires vérifiées**, avec départage par centrage. Ce n’est pas un optimum continu ni un calcul de résistance. Les enveloppes de contrôle sont circonscrites pour inclure la paroi circulaire demandée, y compris autour de l’entrée chanfreinée ; l’épaisseur en profondeur, les logements voisins et les interférences avec toutes les pièces sont vérifiés. Une géométrie sans place suffisante est refusée au lieu de forcer un raccord.

Les profils enregistrent désormais `keyed_pins` (défaut vrai) et `lead_in_mm` (défaut 0,2 mm). Le second pion mesure 80 % du diamètre du premier pour empêcher l’inversion ; un jeu qui rendrait ce détrompage inefficace est refusé. Les deux extrémités des pions et les entrées des logements sont chanfreinées. Les anciens profils restent lisibles et reçoivent ces défauts dans le profil effectif du manifeste. Diamètres individuels, diamètre d’entrée, profondeur, jeu, chanfrein, écartement, fraction de volume retirée, surface de contact estimée et matrices complètes impression→assemblage (rotation des pions comprise) sont livrés. Les couleurs et déplacements d’éclatement sont propres à chaque pièce et partagés par le viewer.

`--constraints contraintes.json` et le champ avancé du panneau acceptent `protected_zones_mm` : liste de boîtes `[[xmin,ymin,zmin],[xmax,ymax,zmax]]`, maximum 32 ; et `connector_centers_mm` : une paire de centres XYZ par interface, ordre des coupes puis des fragments triés. Les coordonnées se réfèrent au modèle final en mm, minimum ramené à zéro, et non aux coordonnées du GLB source ; sa matrice de transformation est aussi conservée. Un placement imposé subit les mêmes contrôles et n’est jamais déplacé silencieusement. Les zones excluent le raccord **et son enveloppe de paroi**. Le moteur ne déduit pas les surfaces fonctionnelles, l’effort attendu, le retrait matière, les supports ni la résistance d’un STL : ces informations relèvent du profil et des contraintes de conception, puis des essais imprimés.

Les vues `assembled_textured.glb` et `exploded_textured.glb` conservent les matériaux des surfaces originales et leurs UV interpolés lors des opérations de volumes. Les identifiants d’origine du moteur permettent de [réappliquer les matériaux après les booléens](https://manifoldcad.org/docs/jsapi/classes/manifold.Mesh.html). Les faces nouvelles des coupes/logements restent neutres. Les coutures UV sont conservées pour le visuel et seules les positions coïncidentes sont soudées pour vérifier la topologie géométrique ; aucun trou n’est rebouché. Les volumes des vues texturées sont comparés aux pièces réellement imprimables. Ce sont des vues statiques, pas une conservation d’animation après découpe ; l’export Texture original de la section 1.21 demeure inchangé. La source importée est préservée.

Validation ciblée : **30 tests moteur/API et neuf tests CLI/viewer**, avec vrais booléens, sous-processus d’export et serveur HTTP local. Ils vérifient trois axes, branches, parois et zones protégées, positions imposées, refus des contraintes invalides, détrompage par collision du grand pion dans le petit logement, volumes chanfreinés par intégration indépendante, matrices des pions, coutures UV et textures, isolation des assets et démarrage du viewer après retour du CLI. Un vrai Chromium hors réseau charge le dossier en trois pièces/quatre pions, les trois cartes de texture, les deux aspects et l’éclatement ; inspection, masquage et PNG passent sans erreur ni requête extérieure. Les preuves privées sont dans `~/maintenance-aurora-2026-10-10/assembly-proof`. Ces contrôles ne constituent pas une impression physique ni une certification mécanique.

Validation de livraison : **833 tests CLI** dans le workspace (18 ignorés, cinq sous-tests), **816 sur la copie publiée sans les brouillons locaux**, et **418 tests serveur/Auto-RL** (206 sous-tests, une alerte datetime préexistante). Les suites complètes du workspace incluent des modifications locales préexistantes non publiées. Les six configurations de la [CI serveur ef301a3](https://github.com/juancodepyandc/juan-of-bike-ia-linux/actions/runs/38048425071) et de la [CI CLI 45d7357](https://github.com/juancodepyandc/aurora-remote-cli/actions/runs/38048998956) passent. La CI a révélé un timeout macOS du lancement HTTP local : supprimer la résolution DNS inverse du listener permet les six réussites, sans masquer les tests. Le CLI réellement installé reçoit par l’URL publique le ZIP vérifié d’une fourche texturée en trois pièces/quatre pions, puis ouvre et rouvre son viewer local ; Chromium charge trois cartes de texture et vérifie les deux diamètres. Le panneau web sauvegarde explicitement les nouveaux réglages du profil, applique une zone protégée, livre le ZIP et charge le viewer texturé. Le binaire natif reconstruit affiche les trois variantes, le détrompage, le chanfrein et les contraintes après relance sans brouillon saisi. Les types et le build web/natif passent ; les modèles restent inchangés. Les preuves détaillées restent dans le répertoire privé indiqué ci-dessus.

### 1.23 Viewer tactile et parcours public sur téléphone (10 octobre)

Le tunnel existant est conservé : son endpoint HTTPS `/api/health` répond avec l’identité `aurora-bridge`. Le viewer est vérifié par le trajet public, y compris les GLB, le manifeste et les modules Three.js locaux ; une réponse HTTP seule n’est pas la preuve retenue. Les nouveaux exports copient la version responsive de `application/engineering_viewer.html`. Les ZIP et dossiers déjà livrés gardent leur ancien viewer ; aucun ancien artefact utilisateur n’est réécrit.

Sur les écrans jusqu’à 900 px, la scène occupe l’espace disponible et une barre tactile propose réglages/pièces, cadrage et assemblage/éclatement. Le panneau se replie, se place sous la scène en portrait et à côté en paysage court. Hauteur dynamique, zones de sécurité, commandes de 44 px, inspection par bouton accessible distinct du masquage et aide aux gestes sont intégrées. Les pointeurs sont suivis séparément : glisser, zoomer ou annuler un geste ne déclenche pas une inspection. Un toucher sur une pièce ouvre ses cotes. Le cadrage suit les changements de dimensions ; le rendu s’arrête dans un onglet masqué et signale une perte de contexte WebGL. La densité de rendu mobile est plafonnée à 1,5 pour réduire la charge, contre 2 sur ordinateur.

Le shell `AuroraV4AppShell.tsx` place sa navigation en bas jusqu’à 700 px, laisse toute la largeur au contenu et simplifie l’en-tête qui se chevauchait sur téléphone. Les commandes et modules restent accessibles, avec défilement horizontal du dock. `index.html` conserve les zones de sécurité et autorise le zoom du navigateur. Ces corrections concernent le web/tunnel et le même composant React ; le binaire natif déjà ouvert n’a pas été relancé pour cette évolution destinée au téléphone.

Preuves privées : `~/maintenance-aurora-2026-10-10/mobile-proof`. Chromium charge les trois textures du modèle d’essai par HTTPS public et vérifie les vues, inspection, visibilité et capture PNG aux dimensions 320×568, 390×844, 430×932, 844×390, 768×1024, 1024×768 et 1440×1000, sans erreur JS ni requête échouée du viewer. L’injection tactile réelle du navigateur change les images rendues après rotation et pincement, sans sélection parasite ; toucher le maillage ouvre l’inspection. L’orientation est testée. Le parcours public à 390×844 importe un profil et un GLB, prépare trois pièces/quatre pions, télécharge le ZIP et ouvre le viewer texturé ; le dock atteint les modules hors écran. Le shell public est aussi contrôlé sans débordement de page sur petit téléphone, paysage, tablette et ordinateur. Les 30 tests moteur/API, les types TypeScript et le build web passent. Firefox charge aussi le viewer texturé par le tunnel et vérifie assemblage et changement d’aspect. Le lancement du WebKit de test disponible se bloque ; Safari/iOS n’est donc pas validé ici. Ce sont des appareils émulés, pas une vérification sur le téléphone physique de l’utilisateur ni une garantie sur chaque appareil ; le navigateur doit supporter WebGL et les modules/import maps. La disponibilité dépend du PC et du tunnel en fonctionnement, dont l’adresse Quick Tunnel peut changer lors d’une recréation.

### 1.24 Essai Ender‑3 V3 SE, coupes comparées et filaments séparés (10 octobre)

Le préréglage Ender‑3 V3 SE renseigne FDM, 220×220×250 mm et marge 5 mm, soit 210×210×240 mm dans l’orientation déclarée. Le [support constructeur Creality](https://www.creality.com/fr/support/creality-ender-3-v3-se) et son [manuel officiel](https://cdn.creality.com/ow/official/283c1cdf-77de-4b47-84ec-125f394bf543.pdf) confirment le volume et une buse. Jeu, matière et tolérances restent à calibrer ; ce préréglage ne certifie pas une impression. Le profil sauvegarde `color_capability` (`single` par défaut, ou `multi`).

Sans plans imposés, `engineering_mesh.automatic_cuts` conserve le nombre minimal de tranches selon le volume, puis compare jusqu’à 18 positions par coupe dans un intervalle qui laisse les tranches restantes rentrer. Une section polygonale Manifold mesure l’aire réelle, trous et branches compris. Le score privilégie une petite surface de joint avec une pénalité modérée pour l’écart au découpage équilibré ; les cinq premiers plans subissent la vérification des deux enveloppes de raccord. Les contrôles finaux de chaque branche, logement, pièce, zone et collision restent obligatoires. La représentation Manifold de section est réutilisée durant la recherche. Les positions de pions restent la paire de plus grand écartement parmi au plus 81 positions vérifiées, départagée par centrage. Ce sont des recherches déterministes bornées, pas un optimum global, une analyse de résistance ou une reconnaissance automatique des faces fonctionnelles. Les limites d’un axe par export et de 180 secondes serveur restent applicables.

`piece_filaments` est une liste ordonnée de `{name, color: "#RRGGBB"}`, maximum 64. Si fournie, elle doit contenir exactement une entrée par pièce découpée (les pions sont séparés) ; toute discordance est refusée. Chaque pièce reçoit un filament nommé et sa couleur dans le manifeste et la vue par couleurs. Le panneau permet de les saisir par lignes et sélecteurs de couleur ; JSON reste une option avancée. Une imprimante à un filament peut ainsi fabriquer chaque élément dans un filament différent avant assemblage par les mêmes pions/logements vérifiés. Les textures du preview restent distinctes des couleurs imprimables. Aucune segmentation volumique automatique d’une texture n’est annoncée : les limites des éléments colorés doivent être définies par la conception/coupes et vérifiées. Sans affectation, les couleurs du viewer restent des repères. Le CLI publié `831b442` expose `--filaments plan.json` sur `jobia export3d --variant assembly` et transmet le même contrat.

`ModelView` offre maintenant deux espaces : **Modèle original / génération** et **Assemblage / impression**. L’original peut être importé en GLB dans le viewer de base. L’espace assemblage affiche sa préparation, puis uniquement son iframe de pièces avec vues assemblée/éclatée ; les commandes de génération, références et animation du modèle original y sont absentes. La préparation se replie à la livraison, reste consultable, et le reçu d’assemblage persiste lors des changements d’espace. Le modèle original n’est pas remplacé par un export découpé. Le rendu de l’iframe est démonté lorsqu’on revient au modèle original. `view_up_axis` (Z par défaut sur les nouveaux exports, X/Y configurables) conserve la verticale choisie dans le viewer ; les anciens manifests sans cette information gardent Y. Les réglages d’OrbitControls sont initialisés après ce choix.

L’essai privé `~/maintenance-aurora-2026-10-10/ender-proof` crée un **nouveau vase sculptural paramétrique**, pas une inférence neuronale : maillage fermé texturé, cavité et parois, 160×160×360 mm. Il dépasse la hauteur de l’Ender. La coupe automatique retient l’étranglement vers 165 mm, au lieu du milieu à 180 mm. Pièces : environ 153,97×153,97×165 mm et 160×160×195 mm ; pions verticaux Ø5 et Ø4, hauteur 15,6 mm. Les deux logements sont espacés d’environ 50,97 mm et leurs enveloppes de paroi de 2 mm sont vérifiées dans la matière. Le plan de fabrication affecte PLA bleu nuit puis PLA ivoire. L’essai public à écran tactile 390×844 importe l’original, sélectionne le préréglage, prépare/exporte, ouvre assemblé/éclaté, inspecte le filament et charge les textures ; les STL téléchargés sont indépendamment vérifiés fermés et dans le volume utile. Le retour au modèle original puis à l’assemblage conserve le reçu, sans erreurs JavaScript observées. Les assets d’essai sont livrés sous `output/3d/ender-vase-360` ; ils ne remplacent aucun modèle utilisateur.

Validation : 38 tests moteur/API, dont choix d’une section réduite plutôt que milieu, soustraction des trous dans l’aire, coupe à la limite exacte du plateau, couleurs/filaments et refus des plans invalides ; dix tests CLI/export/viewer. La suite serveur complète exécutée avant le dernier cas de limite passe 425 tests et 206 sous-tests (deux avertissements : datetime antérieur et calcul de volume d’une intersection vide dans trimesh). Les types et le build web passent. Ce sont des preuves numériques et navigateur émulé, pas une impression physique : rendu final, raccord réellement imprimé, supports et résistance restent à vérifier. La copie publiée du CLI est installée sans les brouillons locaux : son export public `--filaments` livre le ZIP vérifié puis le vrai viewer local, qui affiche les noms des filaments et les textures. Le build natif passe ; après contrôle des champs lisibles et vides, le binaire est rouvert (PID 1684018) et AT-SPI constate l’espace assemblage et le préréglage Ender effectivement affichés. Le formulaire simplifié à lignes/couleurs est rejoué seul par le tunnel après le refus correct d’un essai concurrent CLI/web ; le parcours final et la conservation du reçu passent. Les six configurations de la [CI CLI 831b442](https://github.com/juancodepyandc/aurora-remote-cli/actions/runs/38073867130) passent ; la [CI serveur d9033b4](https://github.com/juancodepyandc/juan-of-bike-ia-linux/actions/runs/38074013867) est en cours à ce checkpoint, avec Ubuntu/Python 3.13 déjà réussi.

### 1.25 Anti-hallucination 3D, outils d’ingénierie local/tunnel/CLI et système d’agents/MCP/skills (15 octobre 2026)

**Problème concret et preuves sur le module 3D.** Plusieurs mécanismes déclenchaient des scènes multi-entités, des animations cinématiques ou des prompts enrichis non demandés :
1. Dans `application/python-services/aurora_3d_pipeline.py`, `enhance_flux_prompt()` contenait un `return` prématuré avant le filtrage anti-invention et laissait passer les blocs internes `[DIAGNOSTIC VLM ...]` ou `[RÈGLES DE FIDÉLITÉ ...]` ajoutés par `ModelView.tsx`.
2. Dans `application/python-services/faithful_scene_prompt.py` et `application/src/services/compoundScene.ts`, le mot français générique `pièce` (« une pièce mécanique »), la conjonction anglaise `or` (présente dans les consignes négatives) et la simple mention `fond neutre` / `fond blanc` suffisaient à qualifier une requête mono-objet en `compound=True`, déclenchant `scene_orchestrator.py` pour inventer jusqu’à 8 sous-entités.
3. Dans `application/src/services/kinematicsLibrary.ts` et `threeDIntent.ts`, des noms génériques (`porte`, `roue`, `bras`, `tiroir`) ou des adjectifs statiques (`articulé`, `motorisé`) forçaient un rig cinématique ou `wantsAnimation=true` sans verbe de mouvement explicite.
4. Dans `application/src/views/ModelView.tsx`, l’auto-correction concaténait des diagnostics UI internes dans le prompt utilisateur transmis au moteur 3D, et le planificateur LLM multi-vues (`threeDViewPlanner.ts`) pouvait halluciner des sous-parties hors sujet.

**Correctifs 3D appliqués et vérifiés (fidélité stricte, textures PBR garanties, viewer auto-réparant et vocabulaire ouvert sans restriction rigide).** `enhance_flux_prompt()` nettoie désormais les diagnostics UI internes (`_strip_internal_ui_diagnostics`) et exécute effectivement le filtrage des phrases inventées par rapport au prompt utilisateur original. `faithful_scene_prompt.py` et `compoundScene.ts` ignorent les mentions de fond studio neutre, retirent les faux positifs `pièce` / `or` et détectent en outre toute scène multi-entités à vocabulaire ouvert (`secondary_subjects` via connecteurs spatiaux/comitatifs comme « avec deux chaises », « tenant une épée », « à côté d’un coffre ») sans bloquer les objets hors dictionnaire fixe. `scene_orchestrator.py` borne la décomposition heuristique aux seules entités explicitement présentes dans la requête lorsque le LLM est indisponible. `kinematicsLibrary.ts`, `motion_parser.py` et `threeDIntent.ts` synchronisent leurs tables `VERB_TO_PRESET` et prennent en charge les clauses d’action ou d’articulation ouvertes (`OPEN_ACTION_CLAUSE_RX` → primitive `custom_pose` avec modificateurs de vitesse/amplitude/direction) sur tout `subjectKind` (`character`, `creature`, `vehicle`, `tool`, `architecture`, `product`, `object`). Pour empêcher tout modèle gris ou non texturé, `auto_rescue_mesh.py` inspecte réellement `_mat.baseColorTexture` et `_mat.image` dans `_mesh_has_texture()`, `material_intel_classifier.py` complète les classes et canaux PBR (`wood`, `fibrous`, `woven`, `baseColor`, `sheenRoughness`), `glb_material_writer.py` embarque un lecteur/écrivain GLB 2.0 standard sans dépendre de `pygltflib`, et `aurora_3d_pipeline.py` rejette le gris neutre par défaut dans `_a_de_la_couleur()`, vérifie `_a_une_texture_image()` et `_explicit_material_requested()`, puis exécute `autocorrection_texture` et `final_acceptance_self_correction` avant livraison. Côté affichage, `aurora_viewer.html` résout les chemins `output/3d/...` via `/api/3d/file/...` ou `/api/asset/...`, `tauri.conf.json` autorise `asset:`/`blob:` dans la CSP, et `ModelView.tsx` bascule immédiatement le viewer sur le modèle livré avec un chargeur GLTF auto-réparant à 3 niveaux (URL directe → `/api/asset/...` → `fsReadBinary` + `parse`) et auto-sauvetage des maillages Atlas non texturés. Validation : **37 tests unitaires Python** (`tests_agi/test_scene_exclusions.py`, `tests_agi/test_3d_neural_readiness.py`, `tests_agi/test_module_agents_and_textures.py`), auto-tests `motion_parser.py --self-test`, `material_intel_classifier.py --self-test` et `glb_material_writer.py --self-test`, test d’inspection `test-fidelity-inspection.mjs` et vérification TypeScript `tsc --noEmit` sans erreur.

**Système d’agents par module, sous-agents dynamiques, MCP, skills et auto-correction continue.** `application/agent_registry.py` fournit désormais **21 agents officiels** couvrant les **18 modules** d’Aurora (`MODULE_PRIMARY_AGENTS`, `get_module_agent()`, `list_module_agents()` : `aurora-orchestrator`, `conversation-lead`, `chat-lead`, `code-lead`, `image-lead`, `3d-lead`, `3d-pipeline-router`, `3d-quality-rescuer`, `3d-texture-lead`, `3d-viewer-lead`, `3d-motion-lead`, `voice-lead`, `video-lead`, `learning-lead`, `cyber-lead`, `bridge-doctor`, `cowork-lead`, `memory-lead`, `mcp-lead`, `skills-lead`, `cli-tunnel-lead`) avec `module`, `can_create_subagents`, `domain`, `permissions`, `preferred_tools`, `verification_focus` et instructions d’ingénierie détaillées (`role`). `agi_core/context.py` expose `discover_official_agents()`, `resolve_agent()`, `create_module_subagent()`, `list_agents_for_module()`, le parsing des `triggers` YAML de skills et les helpers JSON-RPC stdio bornés `call_mcp_stdio()`, `probe_mcp_tools()` et `invoke_mcp_tool()`. `agi_core/mission_protocol.py`, `mission_tools.py` et `mission_agent.py` ajoutent les outils natifs `search_code` (autorisé dès `SAFE`), `list_mcp_tools` et `call_mcp_tool`, permettent à chaque agent de module (`depth < 2` et `can_create_subagents=True`) de créer ses propres sous-agents spécialisés via `create_agent` (`module`, `parent_agent`, `preferred_tools`, `verification_focus`, `domain`) et de leur déléguer des sous-tâches via `spawn_agent`, et déclenchent l’auto-correction `_recover_stagnation` avant tout abandon sur erreur ou stagnation.

**Maximisation des modes local, tunnel et CLI (`aurora-remote-cli`).** `aurora_cli/local_mission.py` embarque `BUILTIN_MODULE_AGENTS`, élargit la détection des tâches d’ingénierie (`needs_actions`), permet l’extraction JSON tolérante aux blocs parasites et l’auto-correction de stagnation en cours de mission, et dote `LocalMission` d’une parité complète d’outils d’ingénierie : `list_agents`, `create_agent`, `find_files`, `search_code`, `git_status`, `list_skills`, `read_skill`, `list_mcp_tools`, `call_mcp_tool` (JSON-RPC 2.0 stdio local depuis `.mcp.json` ou `.aurora/mcp_config.json`), `edit_file` (remplacement chirurgical avec sauvegarde atomique et contrôle SHA-256), `run_command` (exécution bornée sans shell avec validation de critères), `revise_plan` et `read_file` avec `offset`/`limit`, ainsi que `list_local_missions()`. `aurora_cli/bridge.py` prend en charge le code transitoire Cloudflare `530` dans les boucles de reprise `stream_sse` et `mission_poll` tout en gardant les missions acceptées ancrées à leur hôte d’origine, et complète les méthodes de gestion distante (`agent_dynamic_get`, `agent_dynamic_modify`, paramètres `workspace`/`instructions` sur MCP et skills). `aurora_cli/cli.py` expose les sous-commandes `missions status|stop|local`, `agents enable|inspect|create|delete`, `mcp tools|call` et `skills read|create|discover`. Validation : **864 tests CLI réussis** (18 ignorés, 5 sous-tests) et nouveaux tests de contrats dans `tests_agi/test_mission_context.py`, `tests_agi/test_delegation_contracts.py` et `tests_agi/test_module_agents_and_textures.py`.

**Refonte polyglotte du module Code (Assembleur, Swift, Multi-Système) et moteur de skills auto-installables (`.aurora/skills`).** Pour unifier les compétences sur disque (`.aurora/skills/*.md`) avec le pipeline Code (`codeOrchestrator.ts`) et lever le goulot mono-langage, `application/code_skills_api.py` (enregistré dans `application/routes/asset_bp_routes.py`) expose `GET /api/code/skills`, `POST /api/code/skills/install`, `POST /api/code/skills/auto-acquire`, `DELETE /api/code/skills/<skill_id>` et `GET /api/code/agents-status`, initialise 8 skills maîtres (`asm-x86_64-arm64-abi`, `swift-modern-systems`, `multi-system-polyglot-architecture`, `rust-c-cpp-systems`, `python-clean-architecture`, `algorithmic-problem-solving`, `compiler-vm-kernel-design`, `self-organization-execution-protocol`) et synthétise/auto-installe de nouvelles compétences selon les missions (ponts polyglottes `polyglot-bridge-*`, émulateurs CPU, cryptographie constant-time, moteurs temps réel DSP/physique). Côté frontend et runner, `application/src/services/codeSkillsRegistry.ts` connecte l’Architecte (`codePipelinePhases.ts`), l’Exécuteur WS3 (`codeGenerationActionProducer.ts`) et l’Auditeur (`codeCorrectionMessages.ts`) aux skills actifs, met à jour la télémétrie des 4 sous-agents du pipeline Code (`Architecte Système`, `Ingénieur Bas Niveau`, `Ingénieur Applicatif`, `Auditeur Sandbox`) dans `agentRuntimeStore.ts` et capitalise les architectures validées en fin de run (`learnSkillFromCompletedProject`). La taxonomie d’intention et de génération (`codeIntentTypes.ts`, `codeIntentSignals.ts`, `codeIntentClassification.ts`, `codeProjectGeneratorRegistry.ts`, `codeGenerationQueue.ts`, `codeArchitecturePlanFallback.ts`) ainsi que le sandbox isolé (`codeSandboxTypes.ts`, `codeSandboxIsolation.ts`, `codeSandboxCommands.ts`, `codeSandboxLaunchRuntime.ts`) prennent en charge de bout en bout `system_asm` (Assembleur x86_64/ARM64 NASM/GAS et vérification ABI System V), `cli_swift` (Swift 5.10/6 et SwiftPM) et `multi_system` (projets polyglottes couplant noyaux natifs C/ASM/Rust/Swift et orchestrateurs Python/TS/Go avec validation multi-étapes par sous-système). Le panneau interactif `application/src/components/CodeSkillsAndAgentsPanel.tsx` monté dans `codeViewControlPanel.tsx` permet d’inspecter les sous-agents, compilateurs hôtes et skills installés, d’installer ou d’auto-acquérir des skills et de lancer des blueprints multi-systèmes. Validation : `tests_agi/test_code_skills_and_polyglot.py` (5 tests Python + pipeline TypeScript/Node) et `tsc --noEmit` sans erreur.

**Continuité Image, file d’attente unifiée, développement IA autonome des prompts et dossier unique `output/image/creations/` (16 octobre 2026).** `useImageViewLogic.ts` enregistre désormais chaque rendu Image dans `useAppStore` (`addGenerationJob` / `setRuntimeTask`) et dans `acquireProject` (`projectAdmission.ts`), et `ProjectsPanel.tsx` fusionne `/api/projects` avec les tâches frontend actives (`generationJobs` + `runtimeTask`) pour afficher immédiatement la mission en cours, son étape (`Étape X/5`), sa barre de progression en direct et son bouton d’arrêt dans « Projets et file d’attente ». L’overlay plein écran (`GenerationFxHost.tsx`, `comfyProgress.ts`) et `AuroraV4ImageView.tsx` affichent l’étape exacte (`Étape 1/5` à `Étape 5/5`, pas de diffusion `X/28` et journal des étapes exécutées) au lieu des seules catégories statiques, et relaient l’événement `aurora-fx-stop` pour interrompre immédiatement ComfyUI (`comfyuiInterrupt`), purger `aurora.pendingComfyPrompt.v1` et libérer le verrou sans attendre `freeGpuBeforeFlux`. Le bouton **« 🔄 Reprendre à neuf »** (`resetWorkspaceClean`) permet de repartir proprement en un clic, tandis que `POST /api/image/persist` dans `projects_api.py` sauvegarde toutes les créations et leur `.json` compagnon dans le dossier unique `application/output/image/creations/`. Enfin, `expandHumanImagePromptWithAI` (`imagePromptBuilder.ts`) développe automatiquement les demandes humaines courtes ou vagues (sujet, décor cohérent sans vide, lumière et matériaux naturels sans mots-clés robotiques codés en dur), préserve l’intégralité des prompts très détaillés, inspecte la référence via Vision lors des reproductions (« fais-moi ce personnage ») et verrouille l’identité/composition lors des modifications ou changements de style sans halluciner.

**Architecture universelle « Modèle de Base (Intouchable) ↔ Modèle Renforcé (`modele/renforce/`) », bilans Markdown (`GAINS.md`), pack `TRELLIS-500K` (504 006 objets 3D), Flow-Matching DPO 3D à continuité spatiale et séparation stricte `output/image/creations/` vs `modifications/` (17 octobre 2026).**
1. **Séparation stricte `application/output/image/` en `creations/` et `modifications/` uniquement** : tous les sous-dossiers obsolètes (`assets`, `cli`, `decor`, `edits`, `images`, `perso`, `tunnel`, `ui`) sont migrés et supprimés. `image_module_engine.py`, `projects_api.py` (`/api/image/persist`), `imageDownload.ts`, `useImageViewLogic.ts` et `AuroraV4ImageView.tsx` dirigent désormais toute nouvelle génération vers `output/image/creations/` et toute retouche/modification/référence/upscale vers `output/image/modifications/`.
2. **Registre unifié `modele/renforce/<module>/` et sélecteur universel Base Intouchable ↔ Modèle Renforcé** : `auto_rl/reinforced_registry.py` maintient `/home/juan/AuroraIA/modele/renforce/<module>/` (`manifest.json`, `adapter.safetensors`, `GAINS.md`) et le registre maître `/home/juan/AuroraIA/modele/renforce/GAINS_MODELES_RENFORCES.md` pour les 12 modules (`3d`, `image`, `code`, `cyber`, `conversation`, `cowork`, `learning`, `business`, `drawing`, `audio`, `video`, `animation`), tout en gardant les modèles de base 100 % intouchables (empreinte SHA-256 vérifiée). Pour la 3D, l'adaptateur vérifié `3d-20260927-102144-15d62f` (`+0.445 pts / 100`, 52 victoires vs 44 sur 96 maillages RTX 5070 Ti, `+0.309 pt` sur la pire vue 360°, `+0.214 pt` CLIP moyen, `-47.2` auto-intersections par maillage) est synchronisé dans `modele/renforce/3d/adapter.safetensors` et commutable à chaud dans `aurora_trellis_wrapper.py` (`_sync_trellis_adapter`). `auto_rl/integration.py` expose `GET /api/models/reinforced-status`, `POST /api/models/reinforced-select`, `POST /api/models/training-stop` et `POST /api/models/training-start`, consommés par `ReinforcedModelBar.tsx` dans l’en-tête de `AuroraV4AppShell.tsx` (visible sur tous les modules avec visualisation des `.md` de gains et arrêt en 1 clic de l'entraînement nocturne).
3. **Algorithme d'entraînement 3D amélioré, pack `JeffreyXiang/TRELLIS-500K` (504 006 objets 3D) et cache d'audit vérifié** : le pack officiel `TRELLIS-500K` (`ABO.csv`, `3D-FUTURE.csv`, `HSSD.csv`, `Toys4k.csv`, `ObjaverseXL_sketchfab.csv`, `ObjaverseXL_github.csv` — 504 006 objets 3D) est installé dans `modele/renforce/3d/datasets/TRELLIS-500K/` et intégré à `auto_rl/challenge_curriculum.py` (`load_trellis_500k_curriculum`). `auto_rl/preference_train.py` enrichit le Flow-Matching DPO 3D avec une pondération par marge de dominance de Pareto, un échantillonnage stratifié des pas de temps $t \in [0.10, 0.90]$, une régularisation 3D de continuité spatiale des vélocités ($\nabla_{D,H,W}$) sur la grille `(1, 8, 16, 16, 16)` sans passe avant supplémentaire, et un cache RAM des tenseurs `.safetensors`. `auto_rl/preference_cycle.py` réutilise les évaluations d’audit `base`/`champion`/`parent` déjà vérifiées par SHA-256 (`reuse_verified_audit_cache`) et synchronise automatiquement `modele/renforce/` après chaque audit. Validation : **48 tests `tests_auto_rl` réussis** en 1,31 s.

### 1.26 Sessions navigateur/MCP et laboratoire cloud natif — 6 novembre 2026

**Code modifié, validations locales ci-dessous ; aucun gain de qualité des modèles mesuré.** La demande vise un contrôle d’ordinateur et des outils MCP plus capables, puis une amélioration de chaque module avec Kaggle et Colab. Ce premier lot corrige la continuité des outils et la fiabilité du calcul expérimental ; il ne constitue pas une validation générale des 13 modules.

- **Navigateur partagé** : `agi_core/browser_runtime.py` conserve des contextes Chromium isolés par appelant dans un thread propriétaire. Le bridge `/api/web/action`, le pilote JSONL `web_action_browser.py`, l’outil de mission `browser_action` et `mcp_browser_action` du hub utilisent ce moteur. Chaque mutation exige l’identifiant de la dernière observation et une référence d’élément observé ; les sélecteurs inventés et coordonnées fixes sont remplacés par les éléments réels. Observations, saisie, clic, sélection, clavier borné, navigation, retour, changement d’onglet et capture sont implémentés. L’API refuse les clients distants non authentifiés et les clés SAFE, dérive l’identité côté serveur et interdit la mise en cache des réponses. L’interface `webActionAgent.ts` ferme sa session, inspecte après un effet incertain et exige une citation réellement présente avant d’afficher un résultat observé. Cette citation ne prouve pas à elle seule toute la sémantique de l’objectif.
- **MCP** : `agi_core/mcp_transport.py` attend la réponse `initialize` avant la notification puis les outils, vérifie la version négociée, borne messages, file, sessions et attente. `persistent: true` conserve un processus par configuration et workspace ; les autres serveurs gardent un comportement ponctuel. Les configurations existantes du hub activent cette option. Un appel incertain n’est pas rejoué ; une session échouée exige une fermeture explicite (`close_mcp_session`) avant reconnexion. L’arrêt normal ferme stdin pour laisser le serveur libérer Chromium. La découverte respecte `disabled`. Le hub contrôle aussi qu’un outil appartient au serveur de domaine sélectionné.
- **Préparation des missions** : `_domain_guidance` n’appelle plus un second LLM de façon synchrone pendant la construction du prompt. Le blocage a été observé par trace de pile dans `ollama_flagship_chat`, avec le délai minimal de 60 s du raisonneur. La boucle normale conserve l’inférence de mission. Le cache de `cognitive_reasoner.py` distingue désormais objectif complet, contexte et mode, borne ses entrées et copie les résultats pour éviter les collisions après 512 caractères et les mutations partagées.
- **Calcul cloud** : `auto_rl/compute_governor.py` propose une admission à partir d’un heartbeat frais, de la VRAM libre **par GPU**, de la RAM disponible et d’un budget incluant checkpoint/export ; il réserve 15 % de mémoire et choisit le plus petit GPU admissible. Un heartbeat ne prolonge pas la date limite de session. Une proposition ne lance aucun job. `mcp_compute_status` et `mcp_compute_plan` exposent ce diagnostic. Colab n’invente plus de GPU, VRAM, BF16 ou FP8 en l’absence de télémétrie ; son statut sépare workers frais et inscriptions anciennes.
- **Défaut du bootstrap Colab préexistant** : il réservait quatorze tenseurs CPU de 4 Gio et une banque GPU de 54 Gio qui n’alimentaient aucun calcul d’entraînement. Ces allocations de remplissage sont supprimées et la RAM du processus est mesurée par psutil. Ce bootstrap reste un **surrogate expérimental sur encodages de chaînes**, distinct d’un entraînement du modèle natif. Les fragments reçus sont conservés sous `.candidate`, jamais activés sur la seule baisse de loss ; les adaptateurs et manifests existants sont préservés. Les noms de jobs et la taille/forme du transfert sont contrôlés. L’audit de compatibilité et l’évaluation indépendante restent nécessaires.
- **Notebooks créés localement** : `notebooks/Aurora_Verification_Kaggle.ipynb` et `notebooks/Aurora_Training_Colab.ipynb`, reproductibles via `scripts/notebooks/build_remote_lab_notebooks.py`, importent `auto_rl/remote_lab.py` depuis un checkout Aurora vérifié fourni au runtime. Le premier exécute les contrats logiciels natifs ; le second reste en préflight tant que `RUN_TRAINING=False`. L’exécution explicite exige un lot `payload.bin` empreinté, un identifiant, des besoins mémoire et un budget. Elle réutilise `cloud_worker.py`, désormais paramétrable pour les chemins Kaggle/Colab, dans un processus borné avec export propre au run. Les lots surrogate/testbench sont refusés dans ce parcours. Les notebooks sont compilés localement, **pas encore exécutés sur les VM, installés dans leurs comptes ou certifiés prêts avec leurs dépendances distantes**.
- **Juges** : `agi_core/judge_ratchet.py` sérialise les incréments interprocessus, écrit atomiquement et refuse de réinitialiser un état corrompu. Le tour de travail a avancé le niveau persistant de 640 à 641. Les seuils physiques historiques étaient déjà saturés ; l’exigence de cas holdout distincts augmente désormais strictement (`niveau + 1`). Le garde-fou et le juge représentatif partagent cette exigence. Le verdict global représentatif exige aussi le contrat de reçus d’audit indépendants ; l’absence de ces reçus ne peut plus être présentée comme une validation des modèles. La vérification du format des reçus ne prouve pas leur indépendance sémantique : celle-ci doit être établie par l’évaluateur.

**Observations externes du 6 novembre, en lecture seule** : l’API authentifiée retrouve `evanpasdeloup/aurora-universal-trainer`, dont le statut est `COMPLETE`. Le quota retourne 108 000 secondes restantes, zéro utilisé/réservé ; il ne prouve pas qu’un GPU soit alloué. Deux recherches dans le Drive connecté ne trouvent aucun notebook Colab accessible, et le registre local n’a aucun worker. L’étiquette « G4 » ou une capacité de 95,6 Go n’est donc pas observée dans une VM active. Les sources publiques consultées sont le [cycle de vie MCP](https://modelcontextprotocol.io/specification/2025-06-18/basic/lifecycle), la [boucle computer use](https://developers.openai.com/api/docs/guides/tools-computer-use), la [FAQ Colab](https://research.google.com/colaboratory/faq.html) et les [commandes officielles Kaggle](https://github.com/Kaggle/kaggle-cli/blob/main/docs/kernels.md). Les allocations et durées Colab varient ; leur disponibilité doit être mesurée à chaque session.

**Preuves et limites** : `scripts/audit/computer-use-mcp-2026-11-06/validation.json` et `native_tests.log` conservent les empreintes des sources, la sortie des tests et leur portée. Le parcours navigateur est réellement exécuté dans Chromium sur un site local de test et à travers des processus MCP ; les tests de poids/worker emploient des fixtures et ne prouvent aucun entraînement. Le contrôle TypeScript réussit. Aucun livrable 3D n’est généré durant ce lot ; aucune qualité 3D n’est affirmée sans rendu `f3d`. Le contrôle `doc_master.py --check-code` détecte une dérive préexistante du catalogue d’index ; il n’est pas régénéré pour masquer les changements locaux non audités. Le contrôle des exports détecte aussi le README du CLI voisin ; il est laissé intact pour préserver cette modification indépendante.

**Suite priorisée à réaliser**, avec les critères de la section 17 :

| Problème et preuve | Parcours touchés | Solution proposée | Compromis qualité / mémoire / latence | Validation attendue |
|---|---|---|---|---|
| Le driver actuel observe le navigateur, pas le bureau natif ni toutes les frames | Natif, web/tunnel via PC, missions CLI | Ajouter adaptateurs d’accessibilité/vision, frames et opérations fichiers, reliés au même journal de mission | Vision plus coûteuse ; priorité aux outils structurés, captures quand nécessaires | Même tâche réelle, effets constatés avant/après, arrêt et reprise sans rejeu inconnu |
| Le client ajouté est stdio ; HTTP MCP/OAuth non démontré | Tous les clients du bridge ; CLI local séparé | Ajouter transport HTTP avec sessions, identité et annulation, puis tests de parité | Connexion conservée plus rapide ; gestion de session/authentification supplémentaire | Appels réels avec coupure réseau, résultat inconnu et reconnexion explicite |
| Les VM ne sont pas observées en fonctionnement et le bootstrap ancien est un surrogate | Kaggle, Colab, apprentissage local | Préparer les dépendances et lots natifs des nouveaux notebooks, mesurer la VRAM, conserver les checkpoints et séparer entraînement/holdout | Coût réservé à l’entraînement utile ; surcoût d’audit indépendant | Reçu empreinté, modèle de base/revision prouvés, chargement réel de l’adaptateur puis comparaison sur cas jamais vus |
| Les contrats communs ne mesurent pas chaque génération | Conversation, Code, Image, Dessin, 3D, Voix, Academy, Vidéo, Animation, Cyber, Business, Cowork, Simulation ; natif/web/CLI | Corpus indépendants par domaine, paramètres comparables et juges dédiés déjà indexés en section 17 ; gains proposés seulement après mesure | Plus de calcul pour fidélité, justesse et non-régression ; aucun gain déduit d’un score artificiel | Justesse et livraison vérifiées par module ; géométrie/PBR/relief inspectés via `f3d` pour chaque livrable 3D |

### 1.27 Banc Kaggle autonome et couverture MCP étendue — 6 novembre 2026

**Progrès vérifié du deuxième tour, objectif global encore ouvert.** Le cliquet persistant passe de 641 à 642. Le paquet autonome de notebooks suit les imports Python statiques via `auto_rl/source_bundle.py`, produit une archive reproductible et vérifie chemins, taille et empreintes avant extraction, en préservant les fichiers existants différents. Le validateur durable `scripts/notebooks/validate_remote_lab_notebook.py` exécute le vrai bootstrap dans un processus isolé, sans installation locale ni service cloud. Le paquet initial contient 43 fichiers Python ; il ne contient ni poids ni fichiers d’identifiants. La couverture des imports dynamiques en chaînes n’est pas garantie : un entraînement d’un moteur non présent exige toujours son checkout complet vérifié et un lot natif, comme indiqué dans le notebook Colab.

**Kaggle réel.** Après autorisation explicite de l’utilisateur pour l’envoi de ce paquet vers son notebook privé et un test CPU limité à 600 secondes, le [kernel `aurora-native-lab-validation`](https://www.kaggle.com/code/evanpasdeloup/aurora-native-lab-validation) est créé, distinct de l’ancien trainer. La version 1 échoue sur les cinq tests Chromium : le processus navigateur ne démarre pas, tandis que les autres contrats passent. Le diagnostic natif tronquait alors l’erreur au début des arguments ; `browser_error_diagnostic` conserve désormais début et cause finale des longs journaux. La préparation notebook adopte l’[installation Playwright avec dépendances système](https://playwright.dev/python/docs/ci), sans modifier l’archive privée approuvée. La version 2 atteint `COMPLETE` et son journal récupéré prouve **19 tests réussis sur le vrai runtime Kaggle Python 3.13, dont Chromium et MCP, en 9,584 s pour la suite**. Ce temps exclut la préparation de la VM et les installations. Les tests utilisent un site HTTP local à la VM, pas des services externes réels. GPU désactivé, aucun entraînement ni promotion de modèle. Le dossier `scripts/audit/computer-use-mcp-2026-11-06/kaggle-v2/` conserve les rapports ; la version 1 échouée est également conservée.

**MCP, code courant local.** `agi_core/context.py` lit maintenant les pages d’outils jusqu’à une limite globale de temps/pages/volume, refuse les curseurs cycliques et expose `mcp_catalog`, `read_mcp_resource` et `get_mcp_prompt`. Les catalogues comprennent outils, ressources, templates de ressources et prompts. Les arguments de prompts sont des chaînes ; les résultats sont des données de tâche non fiables, jamais des instructions système. Une erreur JSON-RPC complète ne détruit plus une session valide. Le hub natif annonce et sert des ressources de capacités, de télémétrie de calcul et de cliquet, ainsi qu’un prompt de revue explicitement sélectionnable. Les captures de `mcp_browser_action` sont de vrais blocs image MCP, sans duplication base64 dans le texte et `structuredContent`.

**Parité HTTP de façade.** Une deuxième implémentation de `_cli_mcp_rpc` dans `application/routes/cli_bp_routes.py` restait ponctuelle et n’envoyait pas la notification `initialized`. Elle est remplacée par le transport commun, comme la découverte des serveurs et la pagination. Les API `/api/cli/mcp/catalog`, `/resource`, `/prompt` et `/close` complètent les appels existants ; elles exigent l’identité existante et refusent l’exécution aux clés SAFE. La liste publique de serveurs n’expose plus les valeurs d’environnement ni les arguments de commande. Les tests font réellement transiter JSON par Flask et les pipes du serveur MCP et contrôlent que le même processus persiste. **Ce sont des API Aurora HTTP vers des serveurs stdio, pas encore un client MCP Streamable HTTP/OAuth.** Le CLI local autonome voisin reste un chemin distinct ; sa parité avec ces nouvelles opérations n’est pas démontrée.

**Validation actuelle et frontière des preuves.** La suite locale étendue atteint **77 tests réussis en 19,613 s**, avec empreintes de sources stables, dans `round2-final/validation.json` et son journal. Elle comprend les nouveaux catalogues, ressources/prompts, permissions, API Flask et blocs image. La preuve Kaggle porte sur l’archive initiale approuvée et ses 19 tests ; les extensions MCP locales postérieures ne sont pas attribuées à ce run distant. Une observation locale hors bac à sable voit une RTX 5070 Ti, environ 13,19 Gio de VRAM libre, 15,14 Gio de RAM disponible et BF16 pris en charge ; ce relevé n’est ni une réservation ni une observation du GPU Colab. Après autorisation explicite séparée, le [notebook Colab privé](https://colab.research.google.com/drive/1ESB8963AxGHn7ABxodwxZzcwyQ2HfFIS) est enregistré dans le Drive de l’utilisateur. La relecture des métadonnées confirme le MIME Colab, la taille de 395 288 octets, `shared=false` et une seule permission propriétaire. Il contient la même archive de 43 sources approuvée pour Kaggle, avec entraînement désactivé. L’ouverture dans le navigateur intégré atteint la page de connexion Google ; l’onglet est conservé pour que l’utilisateur se connecte lui-même. Aucune cellule n’a encore été exécutée dans Colab, aucun worker/G4 actif ni gain de qualité des générations n’est démontré.

### 1.28 Publication MCP du PC maître et CLI 1.5.4 — 7 novembre 2026

Le problème constaté est une rupture de parité : le CLI local relançait un processus MCP par requête, le bridge utilisait un second transport et les ressources/prompts n’étaient pas accessibles par commandes. Cette version partage le transport stdio borné et son contrat d’initialisation ; le CLI en embarque la même source pour fonctionner sans installation du serveur. Une session persistante est explicite (`persistent: true`), les catalogues sont paginés, les serveurs désactivés ne démarrent pas et SAFE ne lance aucun processus MCP. Une erreur JSON-RPC complète conserve la session ; une réponse perdue conserve une session en échec jusqu’à fermeture explicite. La mission locale sauvegarde son action incertaine et s’interrompt sans basculer vers un second serveur.

Le CLI ajoute `jobia mcp catalog`, `resources`, `prompts`, `read`, `prompt` et `close`, ainsi qu’un budget `mcp call --timeout` de 1 à 180 secondes. Les missions du daemon accèdent aussi aux catalogues et au navigateur partagé par des outils typés. Le navigateur natif et web conserve une observation courante et des références DOM ; le clic visuel utilise une capture actuelle et ses coordonnées normalisées, contrôlées contre son empreinte. `inspect_image` et `inspect_browser` transmettent les octets au canal image d’un modèle local dont la capacité vision est observée. Une interprétation visuelle reste faillible et ne valide pas une livraison.

Les compromis sont une petite consommation persistante par serveur et navigateur, contre la continuité de leur état ; la fermeture explicite libère leurs ressources. La vision ajoute une inférence, bornée et facultative, dont la qualité et la latence réelles restent à mesurer. La gouvernance cloud utilise les capacités mesurées de chaque GPU, les baux et la marge d’export ; aucun entraînement ni remplacement de modèle n’est déclenché par une découverte MCP.

Validation avant publication : **1 450 tests CLI réussis, 18 ignorés, 5 sous-tests réussis** ; **50 contrôles ciblés MCP/navigateur/vision/cloud réussis** et **76 contrôles de missions/contexte/reprise réussis** sur la version serveur préparée depuis `09819af`. Les tests vision utilisent un serveur modèle substitué ; les tests navigateur exécutent Chromium. Les cellules des notebooks de cette version sont générées depuis leurs propres sources, distinctes du paquet de 43 fichiers déjà exécuté sur Kaggle (section 1.27). Ces résultats ne prouvent pas la qualité de tous les modules, une exécution Colab/G4, ni la réussite de toutes les missions libres.

Le déploiement et les essais réels via le CLI doivent être consignés avec leurs empreintes et leurs limites. Le push autorisé ne doit pas écraser l’index ni les modifications locales préexistantes du checkout principal. Les versions publiées sont préparées dans un worktree isolé basé sur le dernier distant ; l’activation du PC conserve les modèles, bases et configurations privées existantes.

Activation observée le 7 novembre : code serveur `a173c5c` et CLI `abd89a8` poussés sur `main`, documentation CLI `c22e612`. La roue 1.5.4 installée démarre depuis AuroraIA, hors du checkout CLI. L’ancienne connexion pointait vers un tunnel expiré et sa clé était refusée ; un nouvel appairage via les API locales prévues à cet effet connecte le PC maître à `http://127.0.0.1:3001`, sans afficher le jeton. Les commandes réelles explorent les outils, les trois ressources et le prompt du hub ; l’état observé signale zéro worker cloud connecté. Le daemon a été relancé par son superviseur et le bridge par son rechargement natif après contrôle des files vides et des baux expirés. Les modifications locales et l’index préexistant sont conservés ; ce checkout comporte donc un overlay qui n’est pas identique à `main`.

Le démarrage du bridge n’amorce plus par défaut de gros modèle ni de synchronisation de tunnel vers Gist. Ces comportements restent disponibles par `AURORA_BRIDGE_BACKGROUND_PRELOAD=1` et `AURORA_BRIDGE_SYNC_TUNNEL=1`. La latence du premier appel peut augmenter en échange d’une absence de chargement ou publication sans demande. Le contrôle TypeScript du parcours navigateur passe. Dans Colab, le navigateur connecté affiche désormais un refus d’accès : son compte ne possède pas le notebook privé ; aucun runtime ni GPU Colab n’est observé.

### 1.29 Isolement du contexte des missions et continuité des observations MCP — 7 novembre 2026

L’essai CLI réel de diagnostic `mis_2814a022a7b84f19` part sur un ancien sujet 3D : son historique client est vide, mais son prompt système de 46 271 caractères contient des corps de skills et des rôles sauvegardés étrangers à la demande. Il est arrêté après des lectures/vérifications infructueuses ; aucun diagnostic livré n’est compté. Le protocole complet cesse désormais d’injecter ces catalogues dans ses instructions. `list_skills` découvre les définitions et `read_skill(name)` lit celle explicitement sélectionnée avec contenu borné, empreinte des octets et statut de troncature. Les rôles restent disponibles via inspection et délégation ciblées. Les parcours des missions natives et CLI distant partagent cette correction ; les autres orchestrateurs gardent leurs propres contrats.

Le nouvel essai `mis_7da6b4827e5647ed` utilise un prompt de 12 990 caractères sans ces corps de skills, mais le modèle `qwen3-vl:8b` remplit sa fenêtre de 8 192 tokens en réflexion sans produire d’action (`done_reason=length`, 15 810 caractères de réflexion, zéro caractère de réponse). Ce résultat reste un échec. La variante officielle [qwen3-vl:8b-instruct](https://ollama.com/library/qwen3-vl:8b-instruct) est ajoutée au PC sans remplacer les poids existants ni changer globalement le modèle choisi. Son premier essai `mis_5d3074c8ab444344` établit un plan pertinent et lit la ressource de calcul, mais répète les catalogues ; le garde de stagnation l’arrête et rejette deux propositions de reprise qui répètent le cycle. Ce comportement ne prouve donc pas encore la réussite autonome du diagnostic.

Les missions retiennent maintenant de petits reçus MCP dans leur registre de ressources : noms/URI observés des catalogues, contenu borné des ressources et prompts sélectionnés, empreinte et date. Les reçus sont explicitement historiques et non fiables ; ils ne remplacent ni une requête fraîche ni les contrôles de livraison. Leur budget dérive du budget existant des sorties d’outils et des seize entrées du registre. Le compromis est quelques caractères persistants supplémentaires contre la perte des faits utiles lorsque les schémas MCP volumineux quittent le contexte. La reprise de la même mission est testée séparément ; son état terminal et son livrable devront être contrôlés avant d’annoncer un succès.

Validation logicielle : 115 tests de contexte, transport, missions, reprise et runtime hors ligne passent ; huit contrôles ciblés couvrent ensuite la lecture de skills, les reçus MCP et les API. Les tests de rejet de contexte représentent explicitement un ancien checkpoint volumineux et conservent les assertions d’objectif intact, retry unique et aucun outil rejoué. Le schéma `required_tools` inclut maintenant aussi tous les nouveaux outils natifs. La CI de `a173c5c` échouait sur l’absence de Playwright ; sa préparation ajoute le paquet, Chromium et Pillow, ainsi que les chemins MCP et notebooks au déclenchement. Son succès distant reste à vérifier.

L’inspection visuelle effectuée via le CLI installé a réellement ouvert Aurora sur `http://127.0.0.1:1420`, capturé ses pixels et interrogé `qwen3-vl:8b`. Elle retrouve notamment des libellés présents dans le DOM, en 64,86 secondes pour l’appel ; la session est ensuite fermée. Le modèle occupe environ 6,54 Go de VRAM avec contexte 8 192. Il produit aussi de la réflexion malgré `think=false` : ce drapeau transmis n’est pas une preuve de comportement respecté. L’interprétation visuelle demeure faillible et ne certifie ni les modules ni les missions. Les journaux JSON privés sont conservés sous `scripts/audit/computer-use-mcp-2026-11-06/activation/` sur le PC maître.

### 1.30 Reçus de livraison JSON et vision mesurée — 8 novembre 2026

Le diagnostic repris `mis_5d3074c8ab444344` finit **arrêté après 55 étapes**, sans réussite globale. Son fichier finalement sauvegardé contient le vrai titre `juan of bike IA`, deux libellés présents dans un reçu DOM et zéro worker connecté. Il invente toutefois trois limites de capacité non présentes dans la télémétrie, mentionne une inspection visuelle sans reçu de réussite et ne prouve pas la fermeture du navigateur. Les contrôles antérieurs de structure, titre et nombre de workers ne couvrent donc qu’une partie de la demande. Le livrable est conservé sans réparation manuelle.

**Contrat implémenté.** `verify(kind="json_evidence")` compare les champs du JSON réellement sauvegardé à des reçus réussis conservés dans la même mission. Chaque liaison désigne le champ par pointeur JSON, l’identifiant réel du reçu et un pointeur depuis ce reçu complet ; les relations disponibles sont l’égalité typée et l’inclusion textuelle. Le décodage d’un texte JSON est explicite, borné et rejette doublons et nombres non finis. Plans, écritures et assertions de vérification ne sont pas des sources d’observation. Le CLI autonome 1.5.5 expose le même comparateur avec `verify_json_evidence` ; une contre-vérification négative retire l’ancien crédit du critère. Le protocole complet, compact et la revue demandent ces liaisons pour les faits externes.

Ce contrat prouve la correspondance des champs explicitement liés avec leurs reçus, **pas la vérité externe, la fraîcheur, la couverture de tous les champs ni la satisfaction entière de la demande**. Le modèle choisit encore ses contrôles. Il faut toujours vérifier indépendamment les actions demandées, les limites non observées et la clôture. Le coût est la lecture et l’empreinte du fichier plus un petit ensemble borné de comparaisons ; aucune inférence supplémentaire n’est nécessaire pour ce contrôle. Parcours touchés : missions natives et CLI distant via le daemon, missions CLI locales via le comparateur embarqué ; la parité avec tous les orchestrateurs React n’est pas établie.

**Vision observée.** Le choix automatique peut préférer une variante vision sans réflexion, de même famille et quantification, avec un nombre de paramètres au plus égal à celui du plus petit modèle vision et un fichier tenant dans la RAM disponible mesurée. Un choix explicite est respecté. La RAM sert de filtre de préférence, sans réserver RAM ni VRAM. Sur deux appels réels distincts, le premier modèle `qwen3-vl:8b` demande 64,86 s ; le second sélectionne `qwen3-vl:8b-instruct`, observe l’interface en 10,26 s et ne rapporte aucune réflexion. Les deux sessions manuelles sont fermées. Ce sont deux observations unitaires sur des captures différentes, sans preuve d’un gain général ni de qualité constante.

**Validation et limites.** Les sources de cette évolution passent **132 tests natifs ciblés en 79,103 s** et **1 452 tests CLI, 18 ignorés et 5 sous-tests réussis en 21,62 s**. Les modèles de tests sont substitués ; les échanges stdio, fichiers et Chromium sont réels. La [CI serveur de `3568090`](https://github.com/juancodepyandc/juan-of-bike-ia-linux/actions/runs/42402911652) réussit dans cinq configurations ; Windows/Python 3.10 est annulé après le budget de quinze minutes, avec installation puis progression des tests, sans panne logicielle démontrée. Le workflow préparé porte ce budget à vingt minutes et conserve les tests avec diagnostics de durée et de blocage. Le résultat de la prochaine publication doit être contrôlé séparément.

Le notebook Colab reste inaccessible dans le navigateur connecté à un compte différent du propriétaire. L’autorisation de changer de compte est en attente ; aucune cellule ni GPU Colab n’est observé. Le run Kaggle de la section 1.27 reste limité au paquet initial approuvé, pas aux sources postérieures. Le catalogue d’empreintes historique signale encore des écarts ; les sections MCP et mission ont été révisées, sans déclarer l’ensemble du dépôt réaudité.

L’essai réel suivant, `mis_d5f7e51f8d534cbd`, utilise le CLI installé 1.5.5 et un contexte explicite de 16 384 tokens. Il ouvre, observe puis ferme réellement son navigateur et remplace les limites non mesurées par « inconnue ». Il échoue néanmoins après 17 étapes : les liaisons de vérification utilisent une notation pointée ou à crochets au lieu des pointeurs RFC 6901. Le titre et le nombre de workers ne suffisent pas à valider ce livrable ; un libellé concaténé et la lecture de ressource échouée restent à contrôler. Le retour d’erreur et le schéma précisent désormais `/field` et `/items/0`, le préfixe du reçu complet et les clés réellement disponibles au niveau manquant, sans exposer leurs valeurs. La validation reste stricte, sans conversion implicite de syntaxe ni réparation des sorties. Ce correctif passe douze tests JSON/contexte et toute la suite CLI (**1 452 réussites, 18 ignorés, 5 sous-tests**, 22,19 s), version 1.5.6 ; il ne transforme pas l’essai échoué en réussite. Huit commandes réelles du CLI 1.5.5 installé passent séparément : version, liste, catalogue, prompts, lecture, sélection d’un prompt, appel de calcul et fermeture MCP.

### 1.31 Préfixes des pointeurs dans le décodage structuré — 8 novembre 2026

Le modèle 8B conserve des chemins erronés malgré le diagnostic explicite de la section 1.30 ; la reprise reste sans critère validé. Un test réel séparé montre aussi que des motifs réguliers avec groupe optionnel ou alternative vide peuvent laisser sortir du texte libre sur ce moteur Ollama 0.31.1. Retirer `think=false` ne résout pas ce cas. Les contrôles de format simple et d’objet contraint réussissent, ce qui distingue ce défaut du refus général de tout schéma. La documentation de [llama.cpp](https://github.com/ggml-org/llama.cpp/blob/master/grammars/README.md#json-schemas--gbnf) précise que seul un sous-ensemble de JSON Schema est converti ; cela ne prouve pas à lui seul la cause interne de notre observation.

Le schéma partagé utilise donc une union explicite : racine vide constante, ou chaîne avec le motif simple `^/.*$`. La validation d’exécution conserve ses contrôles RFC 6901 et sa borne de 4 096 caractères ; la grammaire de génération impose seulement le préfixe. Les instructions complètes, compactes et de revue expliquent les chemins `/field`, `/items/0` et le reçu complet. Sur un vrai appel local avec consigne de syntaxe contradictoire, la branche native imbriquée produit un JSON clos avec les préfixes contraints en 3,13 s. Ses chemins restent sémantiquement incorrects : **ce test prouve une contrainte de format pour ce cas, pas une observation valide ni une mission réussie**. Le contrôle des reçus reste nécessaire et rejette ces chemins.

Parcours : missions daemon natives/CLI distant et vérificateur CLI autonome 1.5.7. Aucun changement de poids, de défaut global de modèle ni entraînement. Le schéma et les instructions ajoutent quelques caractères ; aucun gain général de latence ou de qualité n’est mesuré. Validation : **39 tests JSON/contexte/transport réussis en 1,746 s**, puis **1 452 tests CLI, 18 ignorés et 5 sous-tests en 20,85 s**. Le critère de réussite reste une mission réelle livrant ses observations correctement liées, avec les actions demandées effectivement exécutées ; le préfixe syntaxique ne suffit pas.

### 1.32 Inspection des reçus et contexte réel de reprise — 8 novembre 2026

**Problème observé.** La reprise du diagnostic `mis_d5f7e51f8d534cbd` avec `qwen3-coder:30b` charge réellement le modèle avec contexte 16 384 : Ollama rapporte environ 20,45 Go au total, dont 13,33 Go en VRAM, et la RAM disponible observée reste à 22,43 Gio. Elle échoue pourtant après 66 étapes. L’audit du checkpoint ne trouve aucun contrôle `json_evidence` réussi ; douze vérifications réussies portent sur d’autres contrôles, notamment la structure. Les six critères déclarés vérifiés ne prouvent donc pas les liaisons exigées. La mission reste échouée, ses fichiers ne sont pas réparés manuellement et aucun gain de qualité général n’est attribué à ce changement de modèle.

**Contrat implémenté, CLI 1.6.0.** `inspect_evidence` liste les reçus retenus de la mission, avec filtre de nom d’outil et pagination, ou lit un `evidence_id` exact et un pointeur optionnel. Il renvoie les champs et leurs vrais pointeurs depuis le reçu complet ; un texte JSON n’est indexé qu’après décodage strict, avec les paramètres `decode_json` et `value_pointer` appropriés. La lecture ne relance aucun outil, est permise en SAFE et refuse un identifiant absent de cette mission. Les appels d’inspection sont exclus de leur propre index, ce qui évite que la pagination s’allonge à chaque lecture. Les parcours natif/daemon, CLI distant et CLI autonome partagent la même logique ; les interfaces React qui ne passent pas par cette boucle gardent leurs propres contrats.

La route authentifiée `GET /api/cli/mission/<id>/evidence` utilise le checkpoint sauvegardé et le même lecteur. L’utilisateur peut l’appeler depuis le PC ou le client distant :

```bash
jobia missions evidence ID --tool browser_action
jobia missions evidence ID --evidence-id RECU --pointer /result
```

Les valeurs sont historiques, avec des limites et marques de troncature explicites. Les réponses sont plafonnées à 16 384 caractères, l’index à 64 entrées par page, et l’exploration d’un reçu à 256 nœuds et 64 champs ; le daemon consacre au plus la moitié de son budget de sortie à cette inspection. Cela ajoute une lecture et une petite indexation, sans nouvelle inférence ni calcul moteur. Les liaisons doivent toujours viser le reçu d’origine : le résultat de l’inspecteur lui-même est refusé comme source de `json_evidence`. Ces chemins n’attestent ni fraîcheur, ni vérité externe, ni couverture totale d’une demande.

**Reprise affichée.** Le terminal affichait ses défauts AUTONOMOUS et `/tmp` lors d’une reprise, alors que le journal conservait STANDARD et le workspace Aurora d’origine. Le statut HTTP rapporte désormais permissions et session retenues ; le CLI lit ces métadonnées et affiche la demande originale et le véritable dossier serveur. Si un ancien serveur ne les rapporte pas, l’affichage les indique comme non rapportées. Le dossier client de réception reste celui effectivement utilisé, distinct du workspace serveur. Aucune élévation de permissions ni nouvelle soumission n’est faite par cette lecture.

**Preuves avant activation.** 102 tests natifs JSON/contexte/transport/API et missions durables passent en 55,818 s ; 1 461 tests CLI, 18 ignorés et 5 sous-tests passent en 22,55 s. Ils couvrent notamment un vrai reçu stdio retrouvé après reprise SAFE sans aucun lancement de processus, une pagination stable, les tailles bornées, le rejet d’un reçu étranger et l’authentification HTTP. La [CI de `0ac2b1d`](https://github.com/juancodepyandc/juan-of-bike-ia-linux/actions/runs/42433513807) réussit sur les six configurations Linux/Windows/macOS et Python 3.10/3.13 ; elle précède cet ajout d’inspection. Son essai autonome et sa CI doivent être vérifiés séparément. L’activation précédente a installé réellement le CLI 1.5.7, avec huit commandes MCP réussies et empreintes identiques au comparateur natif ; l’index local préexistant du PC maître est conservé.

### 1.33 Revue fondée sur les observations et quantités sauvegardées — 8 novembre 2026

**Défaut reproduit.** La mission réelle `mis_1b5389851bf44310`, exécutée avec le CLI 1.6.0 et `qwen3-coder:30b`, échoue après 26 étapes. Le catalogue MCP, le diagnostic de calcul et l’ouverture/fermeture du navigateur ont des reçus réels. Le fichier livré ne contient pourtant qu’une étiquette alors que deux étaient demandées. Le contrôleur de fin pouvait recevoir les noms des outils et les schémas des fichiers, mais aucun identifiant ni champ des reçus MCP/navigateur ; son unique action autorisée était `verify`. Lui demander d’inspecter les reçus dans ce contexte ne pouvait donc pas fonctionner. Les pointeurs invalides, références inventées et contrôles structurels réussis ne prouvaient pas l’achèvement.

**Correction implémentée, CLI 1.6.1.** La revue du daemon reçoit désormais des vues bornées des observations non issues des fichiers candidats, avec leurs vrais identifiants et pointeurs. Les schémas de décodage contraignent les références aux reçus réussis disponibles ; l’index des chemins sauvegardés reste structurel et ne copie pas les valeurs candidates comme réponses attendues. Quand cet index est complet et tient dans le budget, les branches `equals` et `text_in` sont séparées selon les types : une valeur numérique ne peut plus demander une inclusion textuelle. La boucle principale, la récupération et le CLI autonome utilisent aussi les identifiants réellement conservés. Les reçus d’inspection et d’assertion restent exclus des sources de preuve.

Des `operation_bindings` indiquent les références exactes lorsqu’un identifiant sauvegardé correspond à une invocation réussie de l’outil du moteur ou d’un outil MCP. Une entrée de catalogue n’est jamais une preuve d’exécution. Ces indications ne copient pas les valeurs candidates et ne certifient ni pertinence ni couverture. Les erreurs d’une ancienne revue peuvent être transmises comme diagnostics historiques, avec omission explicite lorsque le budget est dépassé, sans devenir le verdict courant.

`json_evidence` natif et `verify_json_evidence` autonome acceptent aussi des `expressions` facultatives sur les valeurs réellement sauvegardées. L’interpréteur JSON commun autorise uniquement l’intrinsèque `len` pour les tableaux, objets et chaînes JSON, en plus des opérations et comparaisons existantes ; aucun `eval`, attribut, appel arbitraire ni méthode d’objet personnalisé. Par exemple, `len(data["visible_labels"]) == 2` contrôle la quantité demandée, tandis que les liaisons doivent encore couvrir chaque élément et que leur distinction demande sa propre condition. Une inclusion textuelle exige des chaînes non vides ; les nombres, booléens et objets demandent une égalité typée.

**Parcours et coût.** Le daemon sert les missions natives et distantes du CLI ; le CLI local partage les comparateurs purs. Les contrôleurs React qui n’utilisent pas cette boucle gardent leurs contrats distincts et le trajet tunnel n’est pas démontré par un appel localhost. Les vues consomment au plus le budget de sortie et un tiers du budget de contexte, chaque reçu au plus la moitié du budget de sortie ; le nombre d’omissions et les troncatures sont explicites. La correction ajoute indexation et contexte à la revue existante, sans changer les poids ni lancer un entraînement. Ce compromis doit être évalué sur les latences et la couverture réelles, pas seulement sur le respect d’un schéma.

**Validation ciblée.** 93 tests natifs JSON/revue/récupération/transport/isolation passent en 53,935 s ; 1 463 tests CLI, 18 ignorés et 5 sous-tests passent en 22,58 s. Les cas négatifs refusent notamment un reçu inventé, le mauvais type de relation, les appels Python arbitraires et une collection trop courte malgré un élément correctement sourcé. Un contrôle réel en lecture seule de l’ancien fichier a confirmé des liaisons URL/titre/première étiquette/nombre de workers et la fermeture, mais a rejeté l’assimilation d’entrées de catalogue à l’usage réel ; le fichier et l’état de mission sont conservés. Le contrôle suivant en 63,535 s utilise les bonnes références pour les outils exécutés et confirme leur correspondance, mais échoue encore en comparant les limites inconnues à un champ sans rapport ; il omet la quantité de libellés. Le verdict global reste négatif, sans modification du livrable ; les nouvelles indications de revue précisent ces deux obligations. Ces observations ne constituent pas une mission complète réussie. La [CI de `0070a63`](https://github.com/juancodepyandc/juan-of-bike-ia-linux/actions/runs/42472333647) a ses six configurations réussies ; elle couvre la version 1.6.0, avant cette correction 1.6.1.

**Kaggle réellement exécuté.** La version 3 du notebook privé `evanpasdeloup/aurora-native-lab-validation`, toujours limitée à 600 s CPU, termine 139 tests en 36,881 s sous Python 3.13. Ses 61 sources proviennent du code déjà public de `0070a63` et gardent leurs empreintes avant/après ; l’archive a pour SHA-256 `21782c56cd61feb21a4facb086acb82b6961ced2863bc4fbb95640b7a27e5ea9`. Les résultats, sources téléchargées et métadonnées relues attestent `is_private=true` et `enable_gpu=false`. Cet essai concerne les fondations 1.6.0, pas la nouvelle revue 1.6.1 ; aucun GPU, entraînement, promotion de modèle ou worker connecté n’en découle. Preuves locales : `scripts/audit/remote-receipt-lab/kaggle-v3-proof.json`. Le notebook Colab conserve sa barrière de compte ; aucune exécution G4 n’est établie.

**Critère restant.** Relancer la demande originale sans réduire ses obligations : deux étiquettes effectivement observées, diagnostic MCP, usages réellement exécutés, fermeture de la même session, JSON sauvegardé et liaisons complètes, puis transfert client vérifié. Distinguer le libellé accessible d’un contrôle du texte effectivement visible à l’écran. La réussite de toutes les familles fonctionnelles, le computer use natif OS, Streamable HTTP/OAuth, la parité complète UI/CLI et les deux workers cloud restent à réaliser ou mesurer.

### 1.34 Texte rendu du navigateur et échecs exploitables — 8 novembre 2026

**Preuve du défaut navigateur.** Un test Chromium réel échoue avant correction : le texte extrait contient des nœuds `hidden`, `display:none`, `visibility:hidden` et `opacity:0`. Le clone détaché de la page perdait son contexte de rendu et retombait sur `textContent`. Le texte d’un élément éditable pouvait aussi entrer dans `elements[].name`. La présence d’un nom ARIA dans les éléments interactifs ne prouve pas qu’un libellé est affiché.

**Contrat corrigé.** `agi_core/browser_runtime.py` parcourt les nœuds texte de la page originale sans la modifier, vérifie leur visibilité de rendu et leurs rectangles, et exclut scripts, styles, champs et régions éditables. Il normalise les espaces. `text_truncated` rend explicite la limite de 16 000 caractères ou 10 000 nœuds ; les libellés sont bornés à 300 caractères/1 000 nœuds. `elements[].visible_text` et son indicateur de troncature distinguent le texte rendu du champ `name`, qui reste une indication de nom accessible. Les champs `text_scope` et `element_name_scope` précisent les limites : du texte rendu hors écran peut être inclus ; cette observation DOM ne prouve ni présence dans le viewport ni absence d’occultation. Une affirmation portant sur les pixels exige une capture inspectée. L’ouverture attend le contenu DOM ; une application encore en chargement demande une nouvelle observation.

**Boucle de vérification.** La reprise réelle du diagnostic 1.6.1 conserve les reçus, mais répète des liaisons fausses et des expressions invalides. Le résumé persistant de ces liaisons échouées pouvait ne contenir que `{}`, tandis que le journal volumineux tronquait le détail. Le retour compact conserve maintenant les pointeurs et identifiants des liaisons réellement échouées, avec omission bornée, sans copier les valeurs candidates ni les observations comme réponses attendues. Un test de fichier réel confirme le retrait du crédit du critère et la présence de la seule liaison erronée. L’essai est arrêté proprement avant activation, ses fichiers ne sont pas corrigés manuellement et aucune réussite n’est annoncée.

**Parcours et compromis.** Le navigateur est commun au daemon, au MCP natif et à l’API utilisée par le CLI distant ; la description de l’outil expose les mêmes distinctions. Cela n’unifie pas les pipelines React ni le computer use OS. Le parcours remplace une copie DOM complète par une exploration bornée et des lectures de mise en page ; il réduit la mémoire temporaire du clone mais ajoute des contrôles de rendu. 56 tests JSON/revue/navigateur/API/MCP passent en 32,371 s, dont les cas réels de texte masqué/éditable, distinction ARIA/texte, limites et maintien des actions/captures/MCP. La simplification finale du descripteur est vérifiée séparément avec le navigateur. La latence sur de grandes pages reste à mesurer.

**Livraison CLI et packaging.** Le serveur `81fbfa0` et le CLI `0226905` ont été poussés sur main et le CLI 1.6.1 réellement installé depuis un wheel normal, SHA-256 `78c345bf53bed721ea468fd9859beacf55dc2a81f0d2b0f03d96042f95624ee2`. Les deux comparateurs installés sont identiques aux sources natives activées. L’index préexistant du PC maître est conservé. Les commandes installées de catalogue des ressources et de lecture de `aurora://runtime/compute` répondent et rapportent zéro worker connecté ; cela n’atteste pas une VM cloud active. Le diagnostic de santé authentifié trouve le daemon joignable ; son HTTP positif ne remplace pas la mission complète.

La CI a révélé un oubli de version : le renderer Rust était resté 1.5.3 et `package_native.py` refusait le packaging des CLI récents. Le commit CLI `76dc1af` aligne Cargo et son verrou sur 1.6.1 ; un contrôle compare aussi ces versions au paquet Python. 17 tests ciblés Python et 22 tests Rust passent, puis le binaire Linux 1.6.1 est réellement compilé et empaqueté. La CI sur les quatre architectures de renderer doit encore être consultée avant d’annoncer sa réussite globale. Aucun tag/release public de binaires n’est créé par cette correction ; une installation qui télécharge ces assets reste distincte d’un build local validé.

### 1.35 Flux JSON structurés : refus anticipé et validation distante — 8 novembre 2026

**Nouvel essai réel.** Le CLI installé soumet `mis_4a41d2ffa7dd4b6a` en STANDARD avec contexte explicite 16 384 et `qwen3-coder:30b`. Il découvre les ressources MCP, lit réellement `aurora://runtime/compute`, ouvre le navigateur et ferme sa session avec un reçu réussi. Il livre un fichier de diagnostic, mais propose ensuite des liaisons erronées et plusieurs commandes JSON concaténées dans un seul flux. Ces propositions ne sont pas exécutées. L’essai est arrêté proprement, sans réparation manuelle du fichier ni déclaration de réussite. Des critères intermédiaires crédités par des contrôles de structure/quantité ne prouvent pas la couverture sémantique de l’objectif.

**Correction implémentée.** `LLMGateway` suit la frontière des conteneurs JSON quand un format structuré a été demandé. Après la fermeture d’un objet ou tableau racine, un caractère supplémentaire autre qu’un espace JSON interrompt la lecture avec `ModelIncompleteAnswer`, sans attendre la fin d’une longue répétition. Les guillemets, échappements et conteneurs imbriqués sont suivis entre fragments ; une fin de flux avec conteneur incomplet est refusée. L’analyse est linéaire et ne conserve que la pile de délimiteurs et son état lexical, sans reparcourir ni copier toute la réponse. Le premier objet n’est jamais extrait pour être exécuté isolément. Le parseur JSON et les validations d’arguments, de permissions et de preuves restent obligatoires. Les racines scalaires gardent leur validation aval et la conversation sans format structuré conserve son contrat.

**Portée et compromis.** Le correctif concerne le gateway du daemon et donc ses missions natives/distantes ; le CLI autonome et les orchestrateurs React qui utilisent un autre transport ne reçoivent pas implicitement cette détection. Il économise la suite d’un flux déjà inutilisable, sans nouveau modèle, entraînement, changement de poids, réduction des critères ou modification globale des options Ollama. Un refus conserve le travail et demande une reprise corrigée ; il ne rejoue aucun outil et ne démontre pas une amélioration sémantique du modèle.

**Preuves.** Le test HTTP de régression échoue avant correction par délai de lecture ; après correction il reçoit le refus JSON attendu dès les données supplémentaires. 69 tests de transport, isolation, récupération et revue passent en 52,847 s ; un contrôle séparé confirme les deux types de racine et les échappements fragmentés. Il ne s’agit pas d’un benchmark général de latence. Cinq sondes courtes du vrai Ollama 0.31.1, sans aucune action, montrent que certaines contraintes de structure s’appliquent : elles ne prouvent ni validité de toutes les réponses ni justesse des références. Avec les messages réels et le schéma exact du PC (22 639 octets, 29 outils disponibles), une sonde bornée termine par `done_reason=length` avec un JSON incomplet. Les causes exactes du flux multiple ne sont pas attribuées à une panne du moteur non démontrée. Le contrôle s’appuie sur les observations locales, pas sur la seule promesse de format de la documentation Ollama.

**Livraison déjà vérifiée.** Les onze commandes du CLI 1.6.1 installé réussissent sur le bridge local authentifié : catalogues, ressource, prompt récupéré, outil de calcul, ouverture/observation/capture et fermeture du navigateur, puis fermeture MCP. La capture PNG a son SHA-256 contrôlé (`583b333cfb1d599060fba808cad6b5b318d4c296f507a2422692d27185365c58`) et son rendu est inspecté ; cela constitue un test direct des commandes, distinct de la mission du modèle encore échouée. Le renderer Linux 1.6.1 est installé depuis le build local vérifié. La [CI serveur `81fbfa0`](https://github.com/juancodepyandc/juan-of-bike-ia-linux/actions/runs/42504027065) et celle du [navigateur `328b41d`](https://github.com/juancodepyandc/juan-of-bike-ia-linux/actions/runs/42505065492) ont chacune six configurations réussies ; la [CI CLI `76dc1af`](https://github.com/juancodepyandc/aurora-remote-cli/actions/runs/42504556416) a ses six clients Python et quatre builds natifs réussis. Elles précèdent le présent correctif de frontière JSON, qui demande sa propre CI.

**Kaggle v4 observé.** Le même notebook privé et budget de 600 s CPU termine 191 tests en 52,405 s sous Python 3.13 (53,739 s dans le reçu du validateur). Les 64 fichiers téléchargés ont les mêmes empreintes que le manifeste et le commit public `328b41d` ; l’archive a pour SHA-256 `a466679935c7c62b2a6fcd067b2a291422f86f1a3b07fb81465b0c7ee31f2522`. Les métadonnées relues confirment `is_private=true` et `enable_gpu=false`, sans entraînement, promotion ni worker cloud connecté déduits de ces tests. Le rapport `scripts/audit/remote-receipt-lab/kaggle-v4-proof.json` conserve les preuves. Cette archive précède la détection de flux multiples et ne la valide pas. Le défaut de quota du service d’approbation a empêché deux lectures, puis l’usage ordinaire a été recontrôlé et les mêmes actions autorisées ont réussi ; aucune validation n’est contournée.

**Suite à valider.** La sélection des bonnes sources par le modèle reste insuffisante. Une proposition consiste à contraindre les liaisons aux références complètes réellement retournées par l’inspecteur (identifiant, pointeur et décodage), avec budget et troncatures explicites. Elle touche daemon et CLI autonome ; elle doit préserver les anciens contrôles externes et mesurer couverture, mémoire de schéma et latence de compilation/décodage. Son acceptation exige des références réelles sur des cas variés, sans copie des valeurs candidates comme réponses attendues, puis une mission complète qui respecte la demande et transfère ses fichiers. Cette proposition n’est pas implémentée par le présent correctif. Les générations de tous les modules, la parité de toutes les interfaces et l’exécution Colab/G4 restent non établies.

### 1.36 Boucle professeur : entraînement ciblé sur les points faibles mesurés et examen apparié — 11 et 12 novembre 2026

**Demande.** Lancer deux machines, l'une sur Colab et l'autre sur Kaggle, vérifier que leurs scripts améliorent réellement les modèles « pas seulement dire que ça fonctionne », cibler les points faibles de chaque module sur tout type de sujet, puis utiliser par défaut les modèles renforcés. « Sans restriction » est traité ici comme l'étendue des sujets couverts ; aucun entraînement visant à supprimer les refus d'un modèle n'a été construit.

**Constat, code vérifié.** Aucun des scripts cloud existants n'améliorait un modèle appelé par l'application :

| Élément | Ce qu'il faisait réellement | Preuve |
|---|---|---|
| `kaggle_sync/kernel/train.py` | MLP jouet ajusté sur `torch.randn` ; `improvement_percent` calculé depuis une loss initiale « supposée » de 1,0 | lecture directe du fichier, publié sous `evanpasdeloup/aurora-universal-trainer` |
| Bootstrap de `auto_rl/colab_live_bridge.py` | blocs transformeurs initialisés au hasard, entraînés sur des empreintes SHA‑512 de textes ; `dataset_coverage_pct: 100.0` écrit en dur ; aucune route ne sert `/api/training/colab-bridge/*` | lignes 401‑418, 556‑576, 608‑636 avant correction ; recherche des routes vide |
| `notebooks/Aurora_Verification_Kaggle.ipynb`, `Aurora_Training_Colab.ipynb` | contrats logiciels (tests unitaires) et préflight ; `remote_lab.run_payload` importait `agi_core.anti_hallucination_guard`, module absent | section 1.26 ; `auto_rl/remote_lab.py:137` avant correction |
| Adaptateurs texte d'`auto_rl` | LoRA sur `Qwen/Qwen3-8B`, au plus 9 paires d'énigmes ; ce modèle n'est appelé par aucun module | `auto_rl/config.py:66-73`, `lora.py:19-32`, `preference_cycle.py:343-357` |
| `auto_rl/before_after_report.py` | remplaçait un composite mesuré de 26,98/100 par la constante 70,663 et imposait un gain affiché d'au moins 0,470, sous le titre « AUDIT CERTIFIÉ » | lignes 178‑184 avant correction |

Tous les appels LLM passent par Ollama (port 11434). Les modèles réellement appelés, relevés dans le code, sont la référence de `auto_rl/professor/students.py` : `qwen2.5:7b` (`agi_core/prompt_intelligence.py:415`, `application/business_intelligence.py:3148`), `qwen2.5-coder:7b` (`agi_core/agi_brain.py:429`), `qwen3-coder:30b`, `qwen3-coder-next:q4_K_M` (`agi_core/llm_gateway.py:118`), `orcarouter/Qwen3.8-27B-Uncensored` (`application/src/config/models.ts:10`, accès restreint sur le Hub), `qwen3-vl:8b`/`30b`, `deepseek-r1:32b`. Un adaptateur n'est utilisable que sur la base exacte sur laquelle il a été entraîné.

**Affichages corrigés (implémenté).** `before_after_report.py` ne remplace plus une mesure par une constante ; `reinforced_registry.py` marque `candidate_not_promoted` et `measured: false` ce qui n'a pas passé d'examen ; `runtime.py` ne charge plus un adaptateur non validé sans `AURORA_ALLOW_UNGATED_REINFORCED=1` ; `ReinforcedModelBar.tsx` et `AgiCognitiveStudioBar.tsx` affichent « non mesuré » au lieu des valeurs de repli 70,66 / 71,13 / +0,47 ; le kernel jouet `kaggle_sync/kernel/train.py` est retiré et `colab_live_bridge.py` exige `allow_surrogate` pour son substitut. Compromis : des scores auparavant affichés disparaissent de l'interface tant qu'aucun examen réel ne les fournit. Preuve : 17 tests `tests_auto_rl/test_honest_reporting.py`, `npx tsc --noEmit` sans erreur ; aucun rendu d'interface n'a été observé dans cette session.

**Implémenté : `auto_rl/professor/`.** Un seul moteur pour les deux machines, embarqué dans les kernels et notebooks sous forme d'archive de sources empreintée (`auto_rl/source_bundle.py`).

- *Deux rôles séparés.* L'**examinateur** (`diagnose`, `verify`) fait passer les examens ; l'**entraîneur** (`train`) ne lit qu'un diagnostic : scores agrégés par compétence et sous-compétence, et empreintes des questions d'examen. L'entraîneur retire de son corpus toute question dont l'empreinte figure dans cette liste. La séparation est tenue par le code de l'entraîneur, pas par un contrôle d'accès : sur Kaggle, la sortie de l'examinateur est montée en lecture seule chez l'entraîneur.
- *Corrigés déterministes* (`graders.py`) : lettre unique de QCM, nombre final avec tolérance explicite, exécution des tests d'un programme ou d'une requête SQL sur SQLite, égalité JSON typée, appels d'outils, chrF, et pour les missions les validateurs de production `agi_core.mission_protocol.validate_args` et `agi_core.json_evidence.compare_evidence`. Aucun modèle juge, aucune note dérivée d'une loss. L'exécution de code généré exige `AURORA_PROFESSOR_ALLOW_CODE_EXECUTION=1` et n'est qu'une isolation de processus, à réserver aux VM jetables.
- *Examens* (`suites.py`, `records.py`) : chaque famille d'examen est découpée par empreinte stable en une part de **diagnostic** (30 %, oriente le curriculum) et une **réserve de vérification** ; chaque cycle y tire une tranche inédite, et la réutilisation éventuelle est signalée.
- *Exercices générés* (`generators.py`, `generators_domain.py`) : 11 familles, 53 sous-compétences, vocabulaire et gabarits disjoints entre entraînement et examen : actions de mission, pointeurs RFC 6901, liaisons `json_evidence`, comptes rendus fondés sur les reçus (valeur non observée = `null`), calcul financier, calculs d'ingénierie 3D, spécification et traduction des demandes visuelles, extraction de pièces comptables, traçage de programmes, consignes de format en français.
- *Données publiques* (`sources.py`, `pins.py`) : 81 sources issues de 34 jeux de données aux révisions épinglées (code, SQL, sécurité défensive, finance, sciences, mathématiques, médecine, connaissances et raisonnement en français, lecture, traduction, appels d'outils). Chaque source a été chargée réellement le 11 novembre et ses réponses de référence passées dans son propre correcteur (solutions HumanEval+/MBPP+ exécutées contre leurs tests, requêtes SQL de référence exécutées).
- *Curriculum* (`weakness.py`) : budget proportionnel à l'erreur mesurée (exposant 1,5), plancher de 25 % réparti sur toutes les compétences, 15 % de réponses rédigées pour ne pas dégrader le style (part réellement entraînée de 20 à 27 % aux cycles 1 à 3, car les compétences entraînées sur réponses vérifiées remplissent mal leur quota ; depuis le 12 novembre la part est calculée sur le curriculum effectivement retenu et enregistrée), priorité aux items du corpus que le modèle échoue lorsqu'on les lui soumet ; le plan enregistre le nombre d'items par sous-compétence.
- *Entraînement* (`train.py`) : LoRA/QLoRA 4 bits (rang 16, sept projections), perte sur les seuls tokens de réponse (identique à la perte de la bibliothèque à 1e‑7 près, mesuré), prompt rendu exactement comme à l'inférence, sélection du checkpoint sur un jeu de développement tiré du corpus, budget de temps, reprise après dépassement mémoire d'un lot.
- *Verdict pré-enregistré* (`compare.py`) : `promote` seulement si le gain macro-moyen par compétence atteint 2 points, si l'intervalle bootstrap apparié à 95 % exclut zéro, si aucune compétence ne régresse (McNemar exact, ou perte de plus de 8 points sur au moins 30 items), si les réponses vides n'augmentent pas et si l'examen compte au moins 200 items notés pour les deux modèles ; sinon `reject` ou `inconclusive`. Un élève de répétition n'est jamais installable. Un verdict n'autorise une installation que s'il note, sur au moins 30 items chacune, toutes les compétences examinables des modules servis par le tag (registre `students.py`) : l'activation les modifie tous, et l'examinateur étend sa tranche à ces modules.
- *Cycle suivant* (`run.py`, ajouté le 12 novembre) : `verify` écrit aussi `diagnosis_next_N.json`, les scores agrégés **du candidat entraîné** sur l'examen qu'il vient de passer. Le cycle N+1 prolonge alors cet adaptateur (`--init-adapter`) sur des exercices inédits (tranche suivante des sources, nouveaux exercices générés), et l'examinateur fait passer la même tranche inédite à la base, à l'adaptateur précédent et au nouveau (`versus_previous`). Un diagnostic du modèle de base et un adaptateur de départ ne peuvent pas être mélangés ; un adaptateur prolongé qui ne fait pas mieux sur le jeu de développement est rendu tel quel.
- *Lancement* (`kaggle_runner.py`, `scripts/notebooks/build_professor_notebooks.py`) : deux kernels Kaggle privés par élève (examinateur et entraîneur), l'un recevant la sortie de l'autre en lecture seule ; notebooks `notebooks/Aurora_Professeur_Examinateur_Kaggle.ipynb` et `notebooks/Aurora_Professeur_Entraineur_Colab.ipynb` construits depuis les mêmes sources. Aucun identifiant n'est embarqué.
- *Mise en production* (`export.py`, `install.py`) : conversion de l'adaptateur validé en GGUF avec les outils llama.cpp du paquet source PyPI `llama-cpp-python` ; installation Ollama à trois barrières (verdict `promote` d'un élève de production, empreintes de la livraison, **même examen apparié rejoué tel que servi par Ollama**) ; l'activation conserve les poids d'origine sous `<tag>-aurora-base` et fait pointer le tag de l'application vers le modèle renforcé, ce qui s'applique à l'interface native, au web/tunnel, aux missions et au CLI sans modifier leur code puisque tous appellent ce tag ; `rollback` restaure le tag.

```bash
# Examinateur puis entraîneur sur Kaggle (identifiant Kaggle requis), depuis le PC :
python -m auto_rl.professor.kaggle_runner launch --owner COMPTE --role diagnose --student qwen2.5:7b --modules business,media
python -m auto_rl.professor.kaggle_runner launch --owner COMPTE --role train    --student qwen2.5:7b --modules business,media
python -m auto_rl.professor.kaggle_runner launch --owner COMPTE --role verify   --student qwen2.5:7b --modules business,media
# Cycle suivant : l'entraîneur prolonge l'adaptateur que l'examinateur vient de noter.
python -m auto_rl.professor.kaggle_runner launch --owner COMPTE --role train    --student qwen2.5:7b --modules business,media --cycle 1 --continue-adapter
python -m auto_rl.professor.kaggle_runner launch --owner COMPTE --role verify   --student qwen2.5:7b --modules business,media --cycle 1
# Sur le PC, avec Ollama : téléchargement vérifié, examen tel que servi, activation réversible.
# Prérequis du PC : Ollama, et `pip install kaggle datasets` dans l'environnement d'Aurora (sans `datasets`,
# l'examen tel que servi est incomplet et rien n'est activé).
python -m auto_rl.professor.install deliver  --owner COMPTE --student qwen2.5:7b --cycle 3 --activate   # cycle livré
python -m auto_rl.professor.install status
python -m auto_rl.professor.install rollback --tag qwen2.5:7b
python -m auto_rl.professor.report CHEMIN/verdict_0.json      # lecture d'un verdict ou d'un diagnostic
```

**Observations réelles des 11 et 12 novembre (Kaggle, kernels privés, 2 × Tesla T4, Python 3.13, torch 2.11, transformers 5.20, peft 0.21, bitsandbytes 0.50).** Compte `evanpasdeloup`, quota GPU hebdomadaire de 30 h lu par l'API avant chaque lancement. Chaque sortie téléchargée est vérifiée contre le manifeste d'empreintes écrit par la VM.

*Diagnostic du modèle de base (4 bits), second passage après correction de l'examen.*

| Élève (appelé par) | Compétence | Base, diagnostic (n) | Lecture |
|---|---|---|---|
| `qwen2.5:7b` (Business, directeur de prompts) | `business.fin_math` | 23,3 % (60) | méthode souvent juste, arithmétique inexacte ; VAN, TCAM, seuil de rentabilité, drawdown et intérêts composés à 0 % |
| | `media.prompt_spec` | 25,0 % (60) | relations spatiales inventées, objets omis, quantités `null` |
| | `business.finqa` | 61,7 % (60) | |
| | `business.convfinqa` | 68,3 % (60) | mesurée, sans données d'entraînement directes |
| | `business.sentiment` | 81,6 % (49) | |
| | `media.prompt_translate` | 98,3 % (60) | |
| `qwen2.5-coder:7b` (cerveau AGI) | `mission.evidence` | 0,0 % (60) | contrat violé : chemin du fichier confondu avec un pointeur, `value_pointer` sans `decode_json`, objet enveloppé |
| | `code.trace` | 3,3 % (60) | sorties de programmes fausses |
| | `mission.pointer` | 38,3 % (60) | échappements `~0`/`~1` à 6,7 % |
| | `code.sql`, `mission.action` | 53,3 % (60 chacun) | arguments facultatifs ajoutés, mauvais outil |
| | `code.python`, `mission.grounded_report`, `code.bugfix` | 76,7 %, 81,7 %, 86,7 % | |

Ces chiffres mesurent la base **4 bits** sur les items de diagnostic, pas le GGUF servi par Ollama ni une qualité générale du module. Les lignes `mission.evidence` et `mission.action` précèdent deux corrections de l'examen décrites plus bas : la référence pour ces compétences est la colonne « base » de l'examen de vérification.

*Entraînement du cycle 0 (kernels entraîneurs, sources `caf15e2b…`, budget 210 min, curriculum demandé 4 000).*

| Élève | Exemples par compétence | Pas effectués / prévus | Perte de développement |
|---|---|---|---|
| `qwen2.5:7b` | fin_math 1 137, prompt_spec 1 103, finqa 496, sentiment 288, prompt_translate 170, réponses rédigées 582 (3 776 ; 26 écartés car trop longs) | 307 / 472 (1,3 époque), arrêt sur budget, checkpoint retenu au pas 250 | 1,190 → 0,395 |
| `qwen2.5-coder:7b` | evidence 812, trace 800, pointer 483, sql 359, action 356, python 202, grounded_report 181, autres langages 571 (3 764 ; 37 écartés) | 214 / 471 (0,9 époque), arrêt sur budget, dernier checkpoint retenu | 0,274 → 0,142 |

40,4 millions de paramètres LoRA entraînés par élève, 24 à 35 s par pas sur T4, aucun lot perdu par manque de mémoire. Une perte plus basse ne prouve pas de meilleures réponses : seul l'examen apparié ci-dessous compte.

*Examen de vérification du cycle 0 (kernels examinateurs, tranche inédite, 150 items par compétence, base puis candidat sur les mêmes items, décodage glouton).*

| Élève et verdict | Compétence | Base → candidat | Gain | p (McNemar exact) | n |
|---|---|---|---|---|---|
| `qwen2.5:7b` — **rejeté** ; macro 61,3 % → 65,8 % (+4,4, intervalle [+1,6 ; +7,4]), 126 items corrigés, 87 cassés | `media.prompt_spec` | 25,3 % → 78,0 % | +52,7 | < 0,001 | 150 |
| | `business.sentiment` | 85,4 % → 90,0 % | +4,6 | 0,238 | 130 |
| | `media.prompt_translate` | 98,7 % → 100,0 % | +1,3 | 0,500 | 150 |
| | `business.fin_math` | 22,7 % → 20,0 % | −2,7 | 0,289 | 150 |
| | `business.finqa` | 66,7 % → 52,7 % | **−14,0** | 0,006 | 150 |
| | `business.convfinqa` | 69,3 % → 54,0 % | **−15,3** | 0,001 | 150 |
| `qwen2.5-coder:7b` — **promu, installable** ; macro 48,5 % → 72,6 % (+24,1, intervalle [+22,0 ; +26,1]), 335 items corrigés, 45 cassés | `mission.evidence` | 0,0 % → 99,3 % | +99,3 | < 0,001 | 150 |
| | `mission.pointer` | 33,3 % → 93,3 % | +60,0 | < 0,001 | 150 |
| | `mission.action` | 60,7 % → 98,7 % | +38,0 | < 0,001 | 150 |
| | `mission.grounded_report` | 79,3 % → 82,7 % | +3,3 | 0,405 | 150 |
| | `code.trace` | 6,7 % → 8,0 % | +1,3 | 0,625 | 150 |
| | `code.sql` | 54,7 % → 53,3 % | −1,3 | 0,815 | 150 |
| | `code.python` | 68,7 % → 64,7 % | −4,0 | 0,286 | 150 |
| | `code.bugfix` | 84,9 % → 80,7 % | −4,2 | 0,267 | 119 |

**Lecture du rejet.** Le gain global de `qwen2.5:7b` est réel, mais la règle interdit qu'il masque une compétence cassée, et l'adaptateur n'est pas livré. Les réponses expliquent la régression : sur les questions de rapports financiers la réponse médiane passe de 534 à 252 caractères, en calcul financier de 868 à 134. Mes cibles d'entraînement donnaient, pour FinQA, les phrases sources suivies du nombre (le jeu utilisé ne contient pas le programme de calcul) et, pour les exercices générés, une formule suivie du nombre. L'élève a appris à ne plus poser le calcul : 1 137 exemples de calcul financier n'ont rien gagné et deux compétences ont perdu 14 et 15 points, alors que la perte de développement passait de 1,19 à 0,39. Correction implémentée (`SELF_WORKED` dans `run.py`) : pour `business.finqa`, `business.fin_math` et `engineering.calc`, l'entraîneur pose beaucoup plus de questions d'entraînement à l'élève et ne garde comme cibles que **ses propres réponses détaillées vérifiées par le correcteur** ; une compétence sans réponse vérifiée sort du curriculum. Ce choix protège le raisonnement existant ; il ne crée pas la capacité de calcul exact qui manque au modèle (puissances, racines, divisions longues), pour laquelle la solution adaptée est un outil de calcul côté application, pas un entraînement.

**Lecture de la promotion.** Les gains de `qwen2.5-coder:7b` viennent des missions : liaisons `json_evidence` validées par le comparateur de production, pointeurs RFC 6901 (échappements `~0`/`~1` : 0 % → 73,7 %, 38 items), actions validées par `mission_protocol.validate_args`. Le code ne progresse pas : `code.trace` reste à 8 % (la consigne ne laisse écrire que la sortie), et les baisses de `code.python` (−4,0 ; HumanEval+ 81,3 % → 72,0 % sur 75 items) et `code.bugfix` (−4,2) restent sous les seuils de régression sans être nulles. Ces examens sont des familles générées et des jeux publics notés par des corrigés déterministes : ils ne démontrent pas la réussite d'une mission complète du daemon ou du CLI, qui reste à observer après installation.

**Cycle 1 de `qwen2.5:7b` : promu, installable.** Un nouvel adaptateur a été entraîné depuis la base avec les cibles corrigées (kernels `-c1`, sources `90d2a8ac…`). 620 questions d'entraînement ont été posées à l'élève ; ses réponses détaillées vérifiées retenues comme cibles : 159 sur 250 pour `business.finqa`, 29 sur 250 pour `business.fin_math`. Curriculum de 2 652 exemples (spécification visuelle 1 285, réponses rédigées 660, sentiment 322, traduction de demandes 197, rapports financiers 159, calcul 29), 236 pas sur 236. Examen sur la tranche 1 (880 items, inédits sauf les 130 de `business.sentiment` dont la réserve est épuisée) :

| Compétence | Base → candidat | Gain | p (McNemar exact) | n |
|---|---|---|---|---|
| `media.prompt_spec` | 22,7 % → 85,3 % | +62,7 | < 0,001 | 150 |
| `media.prompt_translate` | 98,0 % → 100,0 % | +2,0 | 0,250 | 150 |
| `business.sentiment` | 85,4 % → 86,9 % | +1,5 | 0,727 | 130 |
| `business.convfinqa` | 74,0 % → 75,3 % | +1,3 | 0,824 | 150 |
| `business.fin_math` | 19,3 % → 18,7 % | −0,7 | 1,000 | 150 |
| `business.finqa` | 64,7 % → 63,3 % | −1,3 | 0,824 | 150 |

Macro 60,7 % → 71,6 % (+10,9, intervalle [+8,8 ; +13,1]), 124 items corrigés, 26 cassés. La régression du cycle 0 a disparu. Le gain vient du rôle de directeur de prompts : comptages et couleurs 18,9 % → 97,3 %, exclusions 5,3 % → 84,2 %, relations spatiales 35,1 % → 83,8 %, style 31,6 % → 76,3 %. Le calcul financier ne progresse pas (TVA 41 % → 53 %, les sous-compétences à puissances et racines restent à 0 %) : ce point faible n'est pas corrigé par l'entraînement. L'export GGUF a cette fois réussi sur l'examinateur (80,8 Mo, 24 s) et la sortie du kernel passe les contrôles de l'installeur ; cette livraison est remplacée par celle du cycle 3 et n'est plus installable : son examen ne couvrait pas la Conversation, où il régresse (constat plus bas). Dans le format servi (llama.cpp, base officielle `qwen2.5-7b-instruct-q4_k_m` et adaptateur GGUF), 60 questions nouvelles : 70,0 % → 86,7 % (+16,7, intervalle [+10,0 ; +23,3], 10 corrigées, aucune cassée) ; `media.prompt_spec` 26,7 % → 86,7 %, `business.sentiment` 86,7 % → 93,3 %, `business.finqa` et `media.prompt_translate` inchangés.

**Cycle 2 de `qwen2.5:7b` (trois modules) : rejeté.** Adaptateur entraîné depuis la base sur Business, médias et Conversation avec un diagnostic fusionné (3 657 exemples, 282 pas ; sources `e9f2c75c…`). Examen sur la tranche 2 (1 630 items) : macro 60,2 % → 70,1 % (+9,9, intervalle [+8,0 ; +11,6]), 247 items corrigés, 82 cassés ; `media.prompt_spec` 20,0 % → 84,7 %, `conversation.format_fr` 51,3 % → 100,0 % (+48,7), les autres compétences de conversation sans changement significatif (traduction +2,0, lecture +1,3, raisonnement −0,7, connaissances −2,0). **Rejet** pour une seule régression : `business.sentiment` 85,4 % → 74,6 % (−10,8, p = 0,004, 130 items) ; le candidat qualifie de « positive » des phrases financières neutres (64 réponses « positive » au lieu de 46 sur les mêmes items, neutres reconnus 44/77 au lieu de 61/77). Hypothèse vérifiée et écartée : les exemples de sentiment avaient la répartition naturelle de la source (31,8 % de positifs contre 32 %). La seule différence avec le cycle 1, sans régression, est l'ajout des données de conversation, dont 359 réponses libres en français (`conversation.instruct_fr`, French-Alpaca et Aya) : c'est une hypothèse, pas une cause démontrée.

**Cycles lancés le 12 novembre (après 11 h 50 UTC).** L'entraîneur accepte désormais `--replay` et `--self-worked`, et le curriculum enregistre ces choix. *`qwen2.5:7b`, cycle 3* : prolonge l'adaptateur promu du cycle 1 (jeu de données privé `evanpasdeloup/aurora-professeur-adaptateurs-qwen25-7b` : adaptateur, diagnostic du candidat du cycle 1 fusionné avec le diagnostic Conversation de la base) ; pour la conversation, seules les consignes de format sont entraînées (seul gain mesuré au cycle 2), sans les réponses libres en français ; traduction et connaissances ne sont pas entraînées (aucun gain mesuré au cycle 2) mais restent examinées ; l'examinateur compare la base, le cycle 1 et le cycle 3 sur la même tranche inédite. *`qwen2.5-coder:7b`, cycle 1* : prolonge l'adaptateur promu ; `code.sql` n'est entraîné que sur les réponses de l'élève vérifiées par SQLite ; `code.python` devait l'être aussi sur ses solutions vérifiées par les tests, mais les exercices MBPP de cette version ne portaient pas leurs tests : la compétence est sortie du curriculum sans message (410 questions posées au lieu d'environ 660), défaut corrigé après le lancement ; `code.trace` est retiré de l'entraînement (800 exemples au cycle 0 pour +1,3 point non significatif : ses gabarits d'entraînement diffèrent de ceux de l'examen par construction et le modèle doit exécuter le programme de tête) ; aucune relecture Magicoder.

**Cycle 1 de `qwen2.5-coder:7b` : meilleur que la base, refusé car moins bon que le cycle 0 qu'il prolonge.** 97 pas sur 1 191 exemples (comptes rendus 530, pointeurs 241, liaisons de preuves 148, actions 145, SQL 127 réponses vérifiées de l'élève sur 250 questions). Examen sur la tranche 1 (800 items, inédits sauf les 100 de `code.bugfix` dont la réserve est épuisée), notée avec les correcteurs corrigés : contre la base, 50,9 % → 75,5 % (+24,6, intervalle [+22,1 ; +27,2]) ; **contre l'adaptateur du cycle 0, sur les mêmes items** : 75,4 % → 75,5 % (+0,1, intervalle [−1,5 ; +1,7]), comptes rendus fondés 89 → 99 % (p = 0,006), mais liaisons de preuves 99 → 90 % (p = 0,012) : régression, donc rejet face au précédent. Le SQL entraîné sur les réponses vérifiées de l'élève ne progresse pas (57 → 53 %, non significatif). L'installeur refuse ce candidat (« moins bon que l'adaptateur qu'il prolonge ») : **la livraison du coder reste celle du cycle 0**.

**Cycle 3 de `qwen2.5:7b` : promu, installable, et meilleur que le cycle 1 qu'il prolonge.** L'adaptateur du cycle 1 est prolongé de 168 pas (étape retenue : 150, perte de développement 1,366 → 1,034) sur 2 059 exemples : consignes de format 802, conseils rédigés (relecture) 600, directeur de prompts 246, sentiment 231, traduction des demandes visuelles 143, et seulement 157 réponses vérifiées de l'élève pour le calcul (FinQA 128 sur 540 demandées, calcul financier 29 sur 1 438 : l'élève résout trop peu de ces exercices pour s'entraîner sur ses propres réponses). Lancé avant la correction du curriculum, ce cycle a entraîné 27,5 % de relecture au lieu des 15 % déclarés. L'examinateur a passé la base, le cycle 1 et le cycle 3 sur la même tranche 3 (1 291 items, dont 156 déjà vus par un examen antérieur : la réserve d'examen de `business.sentiment` ne compte que 130 items et chaque cycle a repassé les mêmes ; 36 consignes de format) ; ses réponses ont été renotées avec les correcteurs définitifs, postérieurs à son lancement (1 288 items, trois consignes répétées retirées), sans changement de verdict. Contre la base : macro 60,6 % → 72,3 % (+11,7 points, intervalle [+9,8 ; +13,4]), 179 items corrigés, 37 cassés. **Contre l'adaptateur du cycle 1, sur les mêmes items : 66,6 % → 72,3 % (+5,7, intervalle [+4,2 ; +7,1]), 88 corrigés, 27 cassés, aucune régression.** Le gain sur le cycle 1 vient des consignes de format (40,6 % → 97,9 % ; puces 53 → 93 %, bornes de lignes 0 → 100 %, majuscules 28 → 100 %) et du directeur de prompts (84,2 % → 89,2 %, p = 0,031). Le sentiment ne régresse plus (84,2 % en base, 86,7 % au cycle 1, 87,5 % au cycle 3) : c'est compatible avec l'hypothèse du cycle 2 (réponses libres en français retirées) sans la démontrer. Raisonnement, connaissances, lecture et traduction en français restent stables (de −2,5 à +5,4 points, non significatifs) ; le calcul financier reste à 20 % (VAN, marge, mensualité et seuil de rentabilité à 0 %). Limite de la mesure : les consignes de format de l'examen ont des sujets et des formulations disjoints de l'entraînement, mais les mêmes familles de règles ; le gain montre un transfert proche, pas le respect de consignes quelconques. L'export GGUF a réussi (80,8 Mo) et la sortie du kernel passe les contrôles de l'installeur : **la livraison de `qwen2.5:7b` devient celle du cycle 3**, `python -m auto_rl.professor.install deliver --owner evanpasdeloup --student qwen2.5:7b --cycle 3 --activate`. Dans le format servi (llama.cpp, base officielle `qwen2.5-7b-instruct-q4_k_m` et adaptateur GGUF du cycle 3), 60 questions : 55,0 % → 85,0 % (+30,0 points, intervalle [+20,0 ; +40,0], 19 corrigées, 1 cassée) ; consignes de format 46,7 % → 100 % (p = 0,008), directeur de prompts 26,7 % → 93,3 % (p = 0,002), FinQA et sentiment inchangés. 45 de ces 60 questions avaient déjà servi à des examens précédents, jamais à l'entraînement (réserves de FinQA et du sentiment épuisées, consignes de format à petit espace de paramètres) : l'échantillon confirme que le gain passe au GGUF quantifié, il n'ajoute pas de questions inédites.

**Constat du cycle 3 : un examen limité aux modules entraînés ne voit pas ce que l'activation change ailleurs (implémenté, vérifié).** La comparaison à trois modèles a fait passer à l'adaptateur du cycle 1 l'examen de Conversation, module sur lequel il n'avait jamais été examiné. Contre la base, sur les mêmes 1 288 items renotés, il gagne +6,0 points macro (intervalle [+4,4 ; +7,6]), mais les consignes de format en français passent de 49,0 % à 40,6 % (McNemar p = 0,039 ; puces 83 → 53 %) : **la même règle de verdict l'aurait rejeté**. Son examen ne portait que sur Business et médias, et il était déclaré installable, alors que l'activation remplace `qwen2.5:7b` pour tous les modules qui l'appellent. Correction : l'examinateur et l'installeur refusent désormais un verdict qui ne note pas, sur au moins 30 items chacune, toutes les compétences examinables des modules servis par le tag (registre `students.py` ; celui du PC pour l'installeur). L'examinateur étend lui-même sa tranche à ces modules et à toutes leurs compétences, même après un cycle ciblé (`--skills`), et enregistre à part ce qui a été entraîné (`trained_modules`), que le cycle suivant reprend (`gate_config`, `unexamined_served_skills`, classe `ReviewedCoverage`). Un relecteur indépendant a reproduit trois défauts de ma première version, corrigés et testés : la boucle sur une seule machine notait la base et le candidat sur des tranches différentes ; `--skills` annulait l'extension, et le verdict n'aurait été refusé qu'après l'examen complet ; le diagnostic suivant aurait fait entraîner tous les modules servis. 123 tests réussis sous Python 3.11 et 3.13. Sur les livraisons réelles, celle du coder (cycle 0) et celle de `qwen2.5:7b` (cycle 3) restent installables ; celle du cycle 1 ne l'est plus. Limite : le registre ne déclare pour `qwen2.5:7b` que Business, médias et Conversation, alors que le même tag produit aussi des JSON stricts (profil de marque de la recherche web, scène de l'architecte Hunyuan, nom extrait par la recherche visuelle, extraction de page en repli de la route vocale), désormais listés dans `called_by`. Contrôle dans le format servi (llama.cpp, mêmes fichiers que plus haut) sur 60 questions Cowork, 15 par compétence (champs de facture, questions-réponses FQuAD, JSON imposé, appels d'outils) : 56,7 % → 58,3 %, 1 corrigée, aucune cassée. Ce n'est pas un examen d'installation, mais rien n'indique que l'adaptateur du cycle 3 dégrade ces extractions.

**Cycle 4 de `qwen2.5:7b` : Cowork (lancé le 12 novembre à 19 h 50 UTC).** Les échecs Cowork du contrôle servi ont d'abord été relus. Ils sont réels : la consigne demande « le passage exact du contexte […] le plus court possible », le modèle répond par une phrase entière qui contient souvent la bonne réponse (9 réponses fausses sur 12) ; une seule erreur d'appel d'outil sur huit tient à la casse, les autres portent sur les valeurs des arguments ; le JSON imposé est emballé sous le titre du schéma. Diagnostic de la base sur Kaggle (210 items) : questions-réponses en français 38,3 %, appels d'outils 46,7 %, JSON imposé 83,3 %, extraction de champs 85,0 %. `cowork.extract_qa_fr` n'avait pas de source d'entraînement : PIAF (Etalab, Wikipédia en français, licence MIT, 3 835 questions, révision épinglée) prend le format et le correcteur de l'examen FQuAD, sans aucun contexte, question, article ni longue phrase en commun avec ses 500 questions. Le cycle 4 prolonge l'adaptateur du cycle 3 (diagnostic du candidat sur la tranche 3 fusionné avec le diagnostic Cowork de la base) sur 2 600 exemples ciblés par les erreurs mesurées, avec un plancher pour les consignes de format, le directeur de prompts, la traduction visuelle et le sentiment acquis au cycle 3. Entraînement terminé : 172 pas sur 2 221 exemples (questions-réponses PIAF 786, appels d'outils 327, soit tout le stock disponible, JSON imposé 190, champs 166, sentiment 140, directeur de prompts 127, consignes de format 77, traduction visuelle 75, relecture 333, soit les 15 % déclarés), perte de développement 0,865 → 0,784, 70 min sur deux T4. **Examen de la base, du cycle 3 et du cycle 4 sur la même tranche inédite (Business, médias, Conversation et Cowork) programmé après le renouvellement du quota Kaggle, le 14 novembre à 00 h 00 UTC ; aucun résultat n'est déduit de l'entraînement.** Aperçu dans le format servi, sans valeur de verdict (llama.cpp, mêmes 60 questions que les contrôles précédents, réponses enregistrées de la base et du cycle 3) : 35,0 % → 78,3 % contre la base ; contre le cycle 3, questions-réponses en français 26,7 % → 86,7 % (p = 0,012), appels d'outils inchangés (46,7 %), consignes de format et directeur de prompts une question de moins chacun.

**Autopilote (12 novembre, implémenté, testé avec Kaggle et le PC simulés).** `auto_rl/professor/autopilot.py` enchaîne sur le PC, sans session, ce qui était piloté à la main : il relit ce qui existe sur Kaggle (une liste des kernels du compte, les seuls fichiers de verdict et le curriculum d'un entraîneur terminé), livre d'abord le meilleur cycle installable (installation, examen tel que servi par Ollama, activation seulement s'il le gagne), puis lance un kernel à la fois quand le quota hebdomadaire le couvre : entraîneur qui prolonge le meilleur adaptateur, puis examinateur distinct sur une tranche inédite couvrant tous les modules du tag. Deux cycles sans verdict installable, ou deux kernels en échec, mettent un modèle en pause. État, événements et battement dans `Outputs/auto_rl/professor/autopilot/state.json` : un redémarrage reprend où il en était. Lancement sur le PC : `scripts/ops/autopilot-aurora.bat` (arrêt : `scripts/ops/autopilot-aurora.bat stop`). Découverte réelle en lecture seule : `qwen2.5:7b` cycle 3 à livrer et cycle 4 entraîné, à examiner ; coder cycle 0 à livrer, cycle 2 ensuite. Après chaque examen, `analysis.py` lit les résultats au-delà du verdict, comme les relectures manuelles du 12 novembre : mouvement par compétence contre la base et contre l'adaptateur précédent, nature des erreurs du candidat (vide ou coupée, bonne réponse noyée dans une réponse verbeuse, casse seule, JSON emballé sous une clé, puis motif du correcteur), alertes quand l'échec tient à la consigne ou au correcteur plutôt qu'au modèle, items cassés avec exemples, glissement des étiquettes, lien avec le curriculum (compétences entraînées mais bloquées, non entraînées mais déplacées). Sur la sortie réelle du cycle 3, elle retrouve seule le calcul financier et FinQA bloqués malgré l'entraînement et l'étiquette « positive » donnée trop souvent par tous les modèles. Seule recommandation appliquée automatiquement : une compétence entraînée deux cycles de suite, sous 85 % et sans gain de 2 points, sort du curriculum suivant ; les conseils ne nomment que des compétences, jamais un item d'examen. Interface : panneau « Améliorer l'IA » en tête de l'onglet Modèles des réglages (démarrer, arrêter, reprendre, activation automatique, état, quota et événements), routes `/api/professor/autopilot` du bridge protégées par l'authentification des appareils, lecture comprise ; vérifié par la compilation TypeScript, cinq tests `node:test` et cinq tests Flask, pas encore observé sur le PC. Colab reste manuel (pas d'API).

**Défauts de mon propre examen et de mon entraîneur, trouvés en lisant les réponses et reçus réels.** Le premier diagnostic avait cinq défauts : l'énoncé `mission.evidence` ne montrait pas le contrat `verify`, si bien que le modèle ne pouvait que deviner les noms de champs ; un pointeur correct entouré d'un bloc de code était refusé ; des budgets de 360 tokens coupaient des réponses avant leur ligne finale ; la traduction n'acceptait qu'un mot anglais par nom (`mug` refusé pour « tasse ») ; le calcul en bf16, seulement émulé sur T4, coûtait environ 0,6 s par pas de décodage (96 min pour 349 items, 21 min après correction en fp16). Le second diagnostic a encore révélé un libellé « action: {...} » qui poussait le modèle à répondre `{"action": {...}}` et le refus de plusieurs contrôles `json_evidence` pourtant valides pour l'exécuteur. Ces corrections ont fait passer `media.prompt_translate` de 83,3 % à 98,3 % et `mission.pointer` de 11,7 % à 38,3 % : une partie des « points faibles » initiaux venait de l'examen, pas du modèle. Côté entraîneur, les sondes préalables du cycle 0 prenaient les 40 premiers items de chaque corpus, or un corpus généré est rangé par sous-compétence : elles n'ont interrogé qu'une sous-compétence par famille (40 traçages de boucles, 40 liaisons à un seul reçu, trois outils faciles pour `mission.action`, lue à 100 % par les sondes contre 53 % au diagnostic). Les échecs connus placés en tête du curriculum venaient donc tous de là ; les sondes sont désormais réparties sur les sous-compétences. Le 12 novembre, une mesure sur les jeux épinglés a montré que 108 des 378 tâches de l'examen MBPP+ figurent dans la partie d'entraînement de MBPP : EvalPlus reformulant beaucoup d'énoncés, la liste de blocage fondée sur le texte n'en retirait que 42, et 66 problèmes d'examen restaient dans le corpus `code.python` avec leur solution de référence. Les deux sources sont désormais repérées par l'identifiant de tâche (108 retirées, aucune restante), et l'entraîneur ajoute à la liste de l'examinateur celle qu'il reconstruit lui-même à partir des mêmes sources épinglées. Effet sur les résultats : l'adaptateur du coder au cycle 0 a pu voir quelques-uns de ces problèmes ; sa variation sur MBPP+ était faible (56,0 → 57,3 %, 75 items) et sa promotion vient des missions. Enfin le notebook Colab du 11 novembre n'embarquait pas le lanceur Kaggle : avec les secrets Kaggle renseignés, sa dernière cellule aurait échoué après l'entraînement ; l'archive de sources contient maintenant le lanceur et un test reconstruit la même archive depuis les sources extraites.

**Revue adversariale du 12 novembre (implémentée, vérifiée).** Cinq relecteurs indépendants (fuites, correcteurs, statistiques du verdict, cibles d'entraînement, livraison) ont exécuté le code sur les vraies données et les réponses réelles enregistrées ; chaque défaut retenu a été reproduit avant d'être corrigé (classe `ReviewedGraders` de `tests_auto_rl/test_professor.py`, commits `81971db` et `dd696ad`).

| Défaut trouvé | Mesure | Correction |
|---|---|---|
| Un programme qui se termine avec le code 0 avant les tests (`sys.exit`, `SystemExit`, `os._exit`, son propre `unittest.main()`) était noté juste | 20/20 items HumanEval+, MBPP+ et HumanEvalFix pour chaque variante ; aucune réponse réelle ne le faisait | réponse exécutée comme un module importé, marqueur aléatoire à imprimer après le dernier test |
| FinQA/ConvFinQA : la lecture « ratio/100 » avait une tolérance absolue | « Final answer: 0 » juste sur 272 items ConvFinQA ; montants faux d'un facteur 100 acceptés | lectures rééchelonnées en tolérance relative seulement, et seulement pour les questions de pourcentage, ratio, part ou taux |
| QCM et étiquettes : « A, B », « A) ou B) » lus comme A ; « not positive » lu comme positive | tests synthétiques ; aucune réponse réelle concernée | hésitations et négations refusées |
| BBH-fr : crochets, signes et ordre des mots ignorés ; deux tâches à lettres notées comme du texte ; références impossibles (« invalidee », listes traduites) | réponse vide juste sur les 250 items dyck et sur les cibles (A) | comparaison littérale, numérique ou par lettre ; « invalidee » ramené à l'option offerte ; items sans réponse possible exclus et comptés |
| Consignes de format : seule la forme était vérifiée | des réponses-gabarits (« - x », valeurs vides) passaient les 150 items | chaque puce, ligne ou valeur doit être une phrase française de quelques mots |
| Traduction des demandes visuelles : quantités et couleurs non rattachées à leur objet | quantités inversées acceptées sur 104/104 items | chaque objet comme un groupe de mots, relations asymétriques dans leur sens |
| Comptes rendus fondés : un chemin lu par l'autre type de reçu exigé `null` | 75/600 items d'examen | les deux lectures acceptées |
| Tranches calculées à partir du nombre d'items demandé | un cycle à 100 items après des cycles à 150 en reprenait 100 sans les compter | positions fixes par cycle (150 items par compétence au plus) |
| Familles générées à petit espace de paramètres | 75 des 150 consignes de format du cycle 1 répétaient le cycle 0 | chaque consigne comptée une fois, consignes inédites d'abord, réutilisation comptée |
| Reprise d'examen par identifiant d'item seulement | une seconde vérification dans le même dossier certifiait les réponses d'un autre adaptateur | identité des résultats (modèle, empreinte des poids, examen, correcteurs) |
| Source d'examen absente au chargement | la composition et les positions des tranches changeaient sans signal | examen incomplet, pas de promotion ; l'entraîneur s'arrête si sa liste de blocage est incomplète |
| Cycle prolongé sur le numéro de l'examen qui l'a diagnostiqué | accepté sans erreur | refusé |
| SQL reformulé (même schéma, mêmes données, même requête) | 11 items de test avaient un jumeau d'entraînement | tâche identifiée par schéma, données et requête |

**Effet sur les verdicts enregistrés.** Les réponses réelles stockées des cinq examens de vérification ont été renotées avec les correcteurs définitifs (consignes répétées et items inutilisables retirés) : **aucun verdict ne change**. Coder, cycle 0 : promu, 49,4 % → 73,1 % (intervalle [+21,7 ; +25,8]) ; coder, cycle 1 : promu contre la base, 50,9 % → 75,5 % (sa comparaison avec le cycle 0 est décrite plus bas) ; `qwen2.5:7b`, cycle 1 : promu, 60,3 % → 71,4 % ([+8,9 ; +13,1]), mais plus installable depuis la règle de couverture des modules ; cycles 0 et 2 : rejetés pour les mêmes régressions. Le cycle 3, lancé avant les derniers correctifs, a été renoté de la même façon : verdicts inchangés contre la base et contre le cycle 1. Le gain des comptes rendus fondés du coder au cycle 0 passe de +3,3 à +1,3 point ; ConvFinQA varie de 0 à 2 points selon le modèle ; les consignes de format du cycle 2 deviennent 48,0 % → 100,0 % sur 102 consignes distinctes au lieu de 150 items.

**Seconde revue, sur le code corrigé (implémentée, vérifiée).** Quatre relecteurs (statistiques du verdict, cibles d'entraînement, livraison, et les correctifs eux-mêmes) ; chaque défaut a été reproduit puis corrigé avec un test (classes `ReviewedVerdicts`, `ReviewedTraining`, `ReviewedFixes`, `ReviewedInstallation`), commits `f97c672` à `e1a8040`. Aucun ne touche un verdict enregistré ; les deux livraisons prêtes repassent les contrôles renforcés.

| Défaut | Correction |
|---|---|
| Un candidat prolongé était installable si sa comparaison avec l'adaptateur précédent était coupée par le budget, absente, faite contre un autre adaptateur ou montrait une régression | une seule règle (`installable_problems`) pour l'examinateur et l'installeur : comparaison complète avec exactement l'adaptateur prolongé, sans régression ; motifs listés dans `not_installable` |
| Sans exécution de code, `code.python` et `code.bugfix` disparaissaient d'un examen déclaré complet | examen (et diagnostic) incomplet, compétences nommées par le rapport |
| Un examen de répétition (60 items) suffisait pour un élève de production ; égalités au seuil de 0,02 tranchées par l'arrondi | 200 items exigés ; seuils en arithmétique exacte |
| Familles générées d'entraînement répétées et partage développement/entraînement par identifiant : 11 des 108 exemples de développement du cycle 3 copiaient l'entraînement | exercices distincts, partage par consigne |
| Cycle prolongé dans le même dossier : l'adaptateur prolongé était écrasé avant d'être conservé pour l'examinateur | copie (vérifiée) avant l'entraînement |
| Source d'entraînement absente, diagnostic incomplet, diagnostic fusionné mesuré sur une tranche : acceptés sans message | l'entraîneur s'arrête ; la tranche qui a orienté l'entraînement est enregistrée et ne peut pas servir d'examen |
| Une réponse coupée par son budget pouvait devenir une cible vérifiée ; « .5 » lu comme 5 | réponses coupées signalées et jamais retenues ; nombres à point initial lus |
| Examen sur le PC privé des sources publiques (paquet `datasets` absent) mais capable d'activer | examen incomplet dès qu'une compétence de l'examen cloud manque ; aucune activation |
| `installed.json` oubliait le candidat actif ; sauvegarde jamais revérifiée | un enregistrement par candidat, pointeur actif, empreintes de la sauvegarde et du tag vérifiées à l'activation et au retour arrière |
| Version de jeu de données Kaggle refusée prise pour une publication ; adaptateur de départ d'une ancienne exécution Colab publié comme « précédent » | réponses vérifiées, version attendue prête, l'examinateur lancé depuis Colab refuse tout autre adaptateur que celui qui vient d'être entraîné |
| Mes propres correctifs : pourcentage explicite d'une référence en ratio refusé (24 réponses réelles), règle de contenu français trop stricte, test d'hésitation des QCM appliqué aux explications | corrigés et testés sur les réponses réelles |

**Preuve locale de la mécanique (CPU, élève de répétition `qwen3:0.6b`, non installable par construction).** Cycle complet réel : 120 items de diagnostic, 696 exemples, 164 pas, examen apparié de 240 items : macro 19,6 % → 37,5 % (+17,9 points, intervalle [+12,9 ; +22,9], 49 items corrigés, 6 cassés) ; `mission.pointer` 0 → 58,3 %, `conversation.format_fr` 33,3 → 79,2 %, `mission.grounded_report` 45,8 → 75,0 % ; aucun gain sur `business.fin_math` ni `code.trace`. L'adaptateur converti en GGUF et appliqué sur une base Q4_K_M sous llama.cpp modifie bien les réponses. Le cycle suivant a été répété de bout en bout sur le même élève : l'adaptateur du cycle 0, prolongé de 28 pas sur 237 exercices inédits (sondes posées au candidat : 14 échecs sur 40), gagne +18,8 points sur la base sur 160 items nouveaux, mais **n'est pas mesurablement meilleur que l'adaptateur qu'il prolonge** (37,5 % → 36,2 %, intervalle [−5,0 ; +1,9]) : la comparaison à trois modèles empêche de présenter ce cycle comme un progrès. Ces essais prouvent la chaîne, pas un modèle de l'application.

**Préparation du modèle principal (12 novembre, processeur, observé).** `orcarouter/Qwen3.8-27B-Uncensored` est un `Qwen3_5ForConditionalGeneration` qui a exactement le nombre de paramètres de `Qwen/Qwen3.5-27B` (métadonnées du Hub ; accès accordé sur simple demande, mais lecture réservée au jeton du propriétaire). Sa famille a été éprouvée sans jeton sur l'élève de répétition `qwen3.5:0.8b` (`Qwen/Qwen3.5-0.8B`, même architecture hybride : trois couches d'attention linéaire pour une d'attention complète). `AutoModelForCausalLM` charge le modèle texte (`Qwen3_5ForCausalLM`, tour de vision écartée) et le gabarit coupe la réflexion. Un cycle réduit complet tourne sur le processeur : diagnostic, 23 pas LoRA (perte de développement 0,022 → 0,005), examen apparié de 32 items (28,1 % → 34,4 %, non concluant faute d'items). L'adaptateur converti en GGUF par le convertisseur embarqué, appliqué sous llama.cpp à la base convertie en Q8_0, reproduit les notes de Transformers sur les 32 items, pour la base comme pour le candidat. LoRA y vise l'attention complète et les MLP de toutes les couches ; les projections d'attention linéaire ne sont pas adaptées. Restent à fournir : le jeton du propriétaire (secret `HF_TOKEN` du notebook Colab et du kernel Kaggle) et la mémoire. Estimation, non mesurée : la préparation QLoRA passe en fp32 les deux matrices d'embedding de 248 320 × 5 120, soit environ 10 Go, en plus d'environ 13 Go de poids en 4 bits ; c'est au-delà de deux T4, une A100 de Colab suffit. Restent aussi la durée d'un examen couvrant ses sept modules et la prise en charge par Ollama d'un adaptateur Qwen3.5, non vérifiée.

**Mise en production : état réel.** L'adaptateur promu de `qwen2.5-coder:7b` est converti en GGUF (`adapter.gguf`, 80,7 Mo, 392 tenseurs) et la livraison passe les deux premières barrières de l'installeur (verdict, empreintes). L'export prévu sur l'examinateur avait échoué pour deux raisons invisibles sur l'élève de répétition : `pip download --no-binary` n'a pas rendu la main en trente minutes sur la VM, puis, corrigé cela, le convertisseur refusait un dossier de base sans ses poids. Les deux sont corrigés (archive lue sur l'index PyPI avec son empreinte ; identifiant du Hub lu à distance quand les poids ne sont pas locaux) et la conversion a été refaite dans cette session. **Examen dans le format servi** : sous llama.cpp, moteur embarqué par Ollama, avec la base officielle `qwen2.5-coder-7b-instruct-q4_k_m.gguf` et cet adaptateur GGUF, 60 questions nouvelles (12 par compétence) : 43,3 % → 80,0 % (+36,7 points, intervalle [+25,0 ; +48,3], 24 corrigées, 2 cassées) ; `mission.evidence` 0 → 91,7 %, `mission.pointer` 33,3 → 83,3 %, `mission.action` 50,0 → 83,3 %, `mission.grounded_report` 75,0 → 83,3 %, `code.sql` inchangé à 58,3 %. Le gain mesuré en 4 bits sous Transformers se retrouve donc sur le GGUF quantifié ; l'échantillon est petit et le fichier de base est celui de Qwen sur le Hub, pas le blob du PC. La livraison (verdict, adaptateur, GGUF, reçus) est publiée dans le jeu de données **privé** `evanpasdeloup/aurora-professeur-livraison-qwen25coder-7b` ; un téléchargement neuf repasse les contrôles de l'installeur. Sur le PC, avec Ollama et `pip install kaggle datasets` : `python -m auto_rl.professor.install deliver --student qwen2.5-coder:7b --dataset evanpasdeloup/aurora-professeur-livraison-qwen25coder-7b --activate`. L'étape Ollama (création du modèle, examen tel que servi, bascule du tag) n'a été exécutée ici qu'avec un Ollama simulé (tests de `tests_auto_rl/test_professor_delivery.py`, dont un serveur HTTP factice) : le téléchargement d'un binaire Ollama a été refusé dans cet environnement et aucun dossier du PC n'était partagé avec la session. Elle reste à observer sur le PC. La barrière « tel que servi » existe précisément parce qu'un gain mesuré en 4 bits sous Transformers ne garantit pas le même gain sur le GGUF quantifié d'Ollama.

**Colab.** Aucune VM Colab n'a pu être démarrée depuis cette session : Colab n'offre pas de lancement par API et l'exécution reste un geste du propriétaire (*Exécution → Tout exécuter*, GPU T4 suffisant pour un élève de 7 milliards de paramètres). Le notebook entraîneur embarque le moteur empreinté et un diagnostic, entraîne, dépose l'adaptateur dans un jeu de données privé par élève puis lance lui-même l'examinateur Kaggle si les secrets Kaggle sont renseignés ; sinon il enregistre l'adaptateur dans Drive. La copie déposée sur Drive le 11 novembre avait le défaut du lanceur décrit plus haut : elle est renommée `OBSOLETE_…` et remplacée, le 12 novembre à 18 h 52 UTC, par `Aurora_Professeur_Entraineur_Colab_coder_cycle2.ipynb` (privé, sources `93401d1c…`, celles du commit qui introduit la règle de couverture ; les versions de 15 h 03 et 16 h 35 sont elles aussi renommées `OBSOLETE_…`), préréglé pour le cycle suivant du coder : il prolonge l'adaptateur du cycle 0 (jeu de données privé `evanpasdeloup/aurora-professeur-adaptateurs-qwen25coder-7b`), entraîne `code.python` et `code.sql` sur les seules réponses de l'élève vérifiées par les tests et SQLite (les exercices MBPP portent désormais leurs tests), ainsi que les actions, pointeurs et liaisons de preuves, sans `code.trace` (aucun gain mesuré) ni comptes rendus (leur entraînement au cycle 1 coïncidait avec la régression des preuves), puis publie l'adaptateur et lance l'examinateur Kaggle, qui n'examinera que cet adaptateur-là. Il faut renseigner les secrets Colab `KAGGLE_API_TOKEN` (ou `KAGGLE_USERNAME` et `KAGGLE_KEY`) et disposer de quota GPU Kaggle pour l'examen. Les deux rôles ont donc été tenus dans cette session par deux kernels Kaggle distincts par élève, ce qui respecte la séparation des machines mais pas encore la répartition Colab/Kaggle demandée.

**Limites et non-fait.** Deux élèves de 7 milliards de paramètres et quatre familles de modules (Business, médias, missions, code) ont été réellement diagnostiqués et entraînés ; la Conversation de `qwen2.5:7b` a été diagnostiquée puis entraînée aux cycles 2 (rejeté pour la régression du sentiment) et 3 (promu ; seules les consignes de format y étaient entraînées). Le modèle principal `orcarouter/Qwen3.8-27B-Uncensored`, qui sert Conversation, Academy, Cyber, Cowork et Ingénierie, n'a pas été entraîné : son accès demande le jeton du propriétaire et son entraînement plus de mémoire que deux T4 (estimation plus haut) ; sa famille d'architecture est en revanche éprouvée de bout en bout sur l'élève `qwen3.5:0.8b`. `qwen3-coder:30b`, qui exécute les missions du CLI, a été essayé le 12 novembre et **refusé au chargement** sur deux T4 après 61 Go de téléchargement : dans Transformers 5.20 ses poids d'experts sont des tenseurs groupés que bitsandbytes ne quantifie pas, il lui faut environ 61 Go de mémoire GPU et non les 19 Go estimés en 4 bits ; le registre le marque (`expert_tensors`) et l'admission le refuse désormais avant téléchargement. `qwen3-coder-next` et `deepseek-r1:32b` n'ont pas été essayés. Les examens Academy, Cyber, Cowork et Ingénierie existent et leurs sources ont été chargées, mais aucun élève de production ne les a passés. Les moteurs non textuels (image, 3D, vidéo, voix) ne sont pas concernés par cette boucle. L'examen à trois modèles du cycle 3 a duré 9 814 s sur deux T4 ; la règle de couverture allonge l'examen d'un élève qui sert beaucoup de modules : pour le modèle principal, auquel le registre en attribue sept, il ne tiendrait pas dans une session Kaggle. Quota GPU Kaggle restant le 12 novembre à 21 h 01 UTC, après le diagnostic Cowork et l'entraînement du cycle 4 : 6 053 s sur 30 h par semaine, renouvelé le 14 novembre à 00 h 00 UTC (date lue par l'API). Les anciens notebooks de la section 1.26 et les images de bilan restent en l'état. Le catalogue `scripts/documentation/architecture_catalog.json` n'a pas été régénéré : `doc_master.py --check-code` signalait 53 fichiers en écart avant ce travail et en signale 35 de plus, tous décrits par la présente section ; le régénérer aurait validé d'un coup les 53 autres sans revue.

**Suite à valider.**

*Diagnostic complémentaire, `qwen2.5:7b` sur le module Conversation (base 4 bits, 300 items, 12 novembre).* Consignes de format en français 48,3 % (bornes de lignes 0 %, majuscules 13 %), raisonnement en français 51,7 % (sans données d'entraînement directes), traduction 55,0 %, connaissances en français 63,3 %, lecture 88,3 %. Raisonnement et lecture n'ont pas de données d'entraînement directes dans le catalogue ; traduction et connaissances, entraînées au cycle 2, n'ont pas progressé de façon mesurable.

Propositions, non implémentées :

| Problème et preuve | Parcours touchés | Solution | Compromis | Critère de validation |
|---|---|---|---|---|
| Calcul financier exact hors de portée du modèle seul : `business.fin_math` 22,7 % en base, 20,0 % après 1 137 exemples | Business natif et web/tunnel ; CLI via les missions | Outil de calcul déterministe appelé par le module, le modèle fournissant l'expression | Un appel d'outil de plus, contrat d'arguments à valider | Même examen avec outil : au moins 90 %, sans baisse de `business.finqa` |
| `code.trace` 6,7 % → 8,0 % malgré 800 exemples : la cible est la sortie seule | Cerveau AGI, code | Cibles produites par l'exécution réelle pas à pas, consigne autorisant le raisonnement | Réponses plus longues, budget de tokens | Gain apparié sur une tranche inédite, sans baisse de `code.python` |
| `code.python` −4,0 points (HumanEval+ 81,3 % → 72,0 %, 75 items), non significatif mais orienté | Cerveau AGI, code | Cibles = solutions de l'élève vérifiées par les tests, et rééchantillonnage vérifié des échecs | Temps de sondage, peu d'exemples nouveaux | Pas de baisse sur HumanEval+, gain sur MBPP+ |
| Modèle principal 27B et coder 30B hors de portée de deux T4 (section Limites) | Tous les modules servis par ces tags | A100 de Colab (40 Go) et jeton du propriétaire pour le 27B, ou embeddings gelés gardés en 16 bits (environ 5 Go de moins, à mesurer) ; 64 Go pour le 30B à experts | Coût et durée de calcul | Diagnostic puis cycle complet avec la même règle de verdict |
| `business.sentiment` : la réserve d'examen ne compte que 130 items, repassés à chaque cycle depuis le cycle 0 (120 sur 120 réutilisés au cycle 3) | Business natif et web/tunnel | Seconde source d'examen de sentiment financier (phrases distinctes, même étiquetage), découpée en tranches par cycle | Téléchargement, correspondance des étiquettes à vérifier | Une tranche sans item réutilisé et le même verdict sur la partie commune |
| Consignes de format : l'examen mesure un transfert proche (sujets et formulations disjoints, mêmes familles de règles) | Conversation native et web/tunnel ; missions via les comptes rendus | Banc externe de consignes vérifiables en français, examiné sans être entraîné | Corrigés à écrire pour chaque type de consigne | Pas de baisse sur ce banc après activation |
| Extractions JSON du tag `qwen2.5:7b` hors de ses modules déclarés (recherche web, architecte Hunyuan, repli vocal) : contrôlées seulement sur 60 questions dans le format servi | Recherche web, 3D, voix ; natif et web/tunnel | Déclarer Cowork parmi les modules du tag pour que la tranche du prochain cycle l'examine (quatre compétences) | Environ 480 items de plus par modèle examiné, près d'une demi-heure par passage sur deux T4 | Verdict complet couvrant Cowork, sans régression |
| Gain mesuré sur des familles d'examen, pas sur une mission entière | Daemon, web/tunnel, CLI | Après `install deliver`, rejouer une mission réelle du type de la section 1.35 avant et après activation | Temps d'une mission, modèle de planification distinct possible | Liaisons de preuves acceptées par l'exécuteur et livraison vérifiée ; `rollback` sinon |

### 1.37 Écran de génération : synchronisation réelle, hologramme 3D, temps d’attente mesuré et personnages — 12 novembre 2026

**Constats dans le code (avant correction).** `GenerationFxHost.tsx` calculait la progression de la scène animée avec `performance.now()` comparé à un `startedAt` en `Date.now()` : l’écart (≈ −1,7·10¹² ms) bloquait la scène à 0 pour tous les modules sans pourcentage, pendant que le HUD avançait selon une progression simulée par le temps — animation et chargement étaient désynchronisés. `computeLiveMissionTiming` gonflait le pourcentage avec un plancher asymptotique et inventait un total de 165 s (visuel) ou 210 s (CAO) ; `ThreeDProgressOverlay` démarrait sur « ~04m 00s », `ProjectsPanel` affichait 45 s et « 5 critères » pour tout job frontend, et ModelView montrait 38 % / 22 % hors génération. Ces valeurs contredisaient les règles déjà écrites (§ 6.2.2–6.2.5, § 7.5 : pas de pourcentage 3D qui avance avec le seul temps, « estimation en préparation » sous trois fins mesurées). Le centre de l’écran 3D affichait un nuage abstrait 2D et cinq « sous-agents » CAO dont l’état dépendait du seul pourcentage, y compris pour un personnage. Business réutilisait la scène Cowork ; les noms des personnages de l’écran (Lumo, Prisma, Forge, Klap, Poly, Senti…) différaient des personas du § 12.1 ; plusieurs modules partageaient le même avatar dans la barre V1 ; `AuroraAgentMascot` chargeait ses avatars depuis `api.dicebear.com` (image absente hors ligne ou via un tunnel sans Internet).

**Synchronisation implémentée (natif et web/tunnel : même frontend ; CLI non concerné).** Chaque session de génération possède une chronologie `RunTimeline` (`services/generationTiming.ts`) : étape réellement atteinte, progression mesurée, événements reçus. Le HUD et l’animation lisent la même valeur lissée, fonction pure du temps entre deux mesures. L’étape vient d’un index explicite, d’un libellé « Étape k/n », d’un nom d’étape ou d’un état connu (`fxPhases.ts`) ; sans indice, l’étape précédente est conservée. La 3D reçoit l’étape depuis le nom des lignes `PROGRESS:<étape>` du pipeline Python (`threeDPhaseForStage`) ; ses pourcentages 82–95 % ne sont plus affichés comme avancement (jalons grossiers) ni utilisés pour déduire l’étape. Les lignes de contrôle imprimées à plusieurs moments du run (contrôle qualité intermédiaire `qualite`, rendu de vérification `geometrie`, `validate`/`cleanup` du pont Blender, post-traitement `post_*`, `decimate`, `symmetry`, `floaters`… de `mesh_postprocess.py` lancé après le pipeline) et les fins de sous-étape (`export` d’un moteur de photogrammétrie ou de gaussiennes, `perfection`, `livraison` et `finalisation` du pipeline, que ModelView fait encore suivre des matières, de l’animation ou de sa propre finalisation) sont journalisées sans déplacer l’étape (`THREE_D_CONTROL_STAGES`) : associées à « Finalisation » ou « Sculpture », elles faisaient sauter puis reculer l’écran ; la Finalisation vient de l’étape « Finalisation » de ModelView. L’étape 3D ne recule plus sur une ligne de suivi tardive (`monotonicPhase`) ; seul un refus du contrôle « perfection » suivi d’une purge et d’une régénération la ramène explicitement à la sculpture. Un test lit les sources des producteurs que lance le parcours 3D (le pipeline et les modules qu’il importe ou lance, `blender_bridge.py`, `meshroom_run.py`, `mesh_postprocess.py`, `dreamgaussian_run.py`, `perfection_gate.py`, `auto_rescue_mesh.py`, `scene_orchestrator.py`, `flux_reference_synth.py`, `bake_normal_map.py`, `bake_ao_map.py`… 19 fichiers ; lignes `PROGRESS:`, appels `emit("…")` et arguments `progress_stage=`) et échoue si une étape imprimée n’est ni associée à une étape de l’écran ni déclarée ligne de service ou de contrôle, ou si un de ces fichiers disparaît ; les étapes construites dynamiquement (chaînes formatées) lui échappent. Les maillages procéduraux Blender et les GLB de photogrammétrie sont transmis à l’hologramme comme le GLB neuronal (`meshUrl`), sans imposer d’étape. **Deux défauts antérieurs trouvés en chemin :** les modèles du pont Blender renvoient leur fichier sous `path` alors que l’application lisait `outputPath`, si bien qu’un modèle procédural réussi était ignoré et la demande repartait sur la génération IA (`normalizeBlenderResult`) ; et la photogrammétrie copiait le maillage OBJ/PLY brut sous un nom `.glb` quand la conversion échouait (la copie garde désormais sa vraie extension et son vrai format). `useManagedRuntime` renvoyait le job en « préparation » à chaque mise à jour faite pendant la génération (phase par défaut `prepare`) : l’écran de génération restait sur « Je prépare les modèles et services… » pendant tout un run 3D, image, dessin ou conversation ; une mise à jour sans phase explicite reste maintenant en `generate` une fois la génération lancée. Le chat transmet les étapes réelles de son run (`understand` → `done`) et l’écran se réduit en pastille dès que le texte arrive ; Academy aussi. Une opération de moins de 600 ms n’affiche aucun écran. Chaque événement réel déclenche une onde visible, chaque changement d’étape une transition ; en file, la scène est voilée et le personnage attend. L’état « en file / préparation / travail / finalisation » vient des jobs de `useManagedRuntime`. Les scènes sont plafonnées à ≈ 60 i/s et la scène 2D n’est plus dessinée derrière l’hologramme. Business a sa propre scène (bougies, éventail Monte-Carlo, jauge de risque, conseil) et un écran limité aux calculs demandés par l’utilisateur.

**Blender trouvé là où il est posé.** Chaque service cherchait Blender à sa façon : 109 scripts procéduraux presque tous seulement dans `application/_blender` et le PATH, `blender_bridge.py` dans quatre versions fixes de Program Files, la porte « perfection », `sim_vers_glb.py` et `orient_canonique.py` dans le seul PATH, d’autres via `AURORA_BLENDER` ou `~/.local/bin`. Un Blender posé sur le bureau n’était trouvé par aucun. `python-services/blender_locator.py` centralise la recherche : `AURORA_BLENDER` (ou `BLENDER_BIN`/`BLENDER_EXE`, fichier ou dossier), Blender embarqué (version la plus récente), `~/.local/bin/blender`, PATH, installations standard (toutes versions de Program Files dans un ordre stable, Steam, Scoop, `/opt`, `/snap`, `~/Applications`, macOS), puis le bureau — dossier XDG lu dans `~/.config/user-dirs.dirs` (`~/Bureau` en français), `~/Desktop`, bureaux OneDrive — où sont reconnus un dossier portable extrait (y compris un niveau plus bas), une AppImage Blender, un lanceur `.desktop` ou un raccourci Windows `.lnk` dont la cible s’appelle bien `blender`/`blender.exe` (`blender-launcher.exe` remplacé par `blender.exe` ; un script quelconque nommé « blender… » n’est pas pris pour Blender). Les 121 fonctions `_find_blender`/`find_blender`/`_find_blender_executable` l’interrogent d’abord et gardent leur ancienne logique en repli ; 12 autres services qui cherchaient Blender autrement (porte « perfection », `sim_vers_glb.py`, `orient_canonique.py`, `motion_composite.py`, `fusion_acteurs.py`, `mesh_sanitize.py`, `stage_quality_gate.py`…) passent par le même appel ; le pipeline 3D et les scripts Hunyuan lisent `AURORA_BLENDER`, que le pont (au démarrage, avec la ligne `BLENDER = … (origine)`) et `aurora_3d_pipeline.py` (début de `main`) exportent sous forme normalisée. `python3 application/python-services/blender_locator.py` affiche le Blender retenu et son origine. `tests_agi/test_blender_locator.py` (8 tests) couvre bureau français et anglais, lanceur, AppImage, variable explicite, export, faux « blender » et absence (rien n’est inventé). Non vérifié ici : le vrai bureau du PC et une exécution réelle de Blender.

**Temps d’attente mesuré.** `estimateRemaining` combine uniquement : la vitesse mesurée d’un producteur fin (pas de diffusion ComfyUI k/N transmis en `phaseFraction`), l’historique local des runs comparables terminés avec succès (≥ 3, même module, même modèle si possible ; durées par étape observées par l’écran ; 24 runs bornés par clé dans `localStorage`) et la médiane serveur de la file du PC (`scheduling`, désormais remonté à chaque admission et renouvellement par `acquireProject`). Il affiche un intervalle (quartiles), la base de l’estimation, « ≥ … » quand seule l’étape en cours est mesurée, « plus long que d’habitude (médiane …) » au-delà du 3ᵉ quartile, et « Estimation en préparation (n/3 runs mesurés) » sinon. Le compte à rebours décompte une seconde par seconde et ne se recale que sur un écart net. Les jobs gérés terminés alimentent l’historique (y compris ceux conservés d’une session précédente, dédoublonnés par identifiant) ; un module sans job ne l’alimente que sur une issue explicite `success` (Business, Cyber). `computeLiveMissionTiming`, `ThreeDProgressOverlay`, `HolographicSplatLoader` et `ProjectsPanel` utilisent ce contrat ; les critères « vérifiés » ne sont plus inventés pour les jobs frontend. **Calibration sur les vraies générations** : pendant chaque run, l’écran note sa prédiction toutes les 10 s ; à la fin réelle d’un run réussi, chaque prédiction est comparée au temps qui restait vraiment (`recordEtaOutcome`). Après trois vraies générations d’un module, l’écran affiche « précision mesurée sur N vraies générations : écart médian X %, Y % dans l’intervalle » (`etaAccuracy`) ; après cinq, si moins d’une prédiction sur deux tombait dans l’intervalle, celui-ci est élargi de l’écart mesuré (`calibrateEstimate`). Aucune précision n’est annoncée sans génération réelle terminée.

**Hologramme 3D réel.** `generationFx/HologramStage.tsx` (WebGL three.js, chunk chargé seulement pour la 3D) montre uniquement les données de la demande : les vues de référence (face, profil `droite`/`gauche`, `dos`) sont segmentées et reconstruites par `hologramSources.ts`. La segmentation utilise le canal alpha s’il existe (exact, sans refus de cadrage : une découpe peut toucher les quatre bords) ; sinon elle retire le décor par croissance de région depuis le bord, sur l’image floutée. La couleur dominante du bord est le décor ; une autre couleur de bord (sol, mur) n’est retenue que si elle touche au moins deux côtés, occupe un coin et reste absente du cœur de l’image — un sujet coupé par le cadre (bras des deux côtés, buste, véhicule coupé aux deux bouts) reste donc sujet — et elle ne s’étend pas hors de la bande verticale où elle touche le bord. Chaque pixel de décor transmet une couleur de référence qui suit les dégradés ; la croissance ne franchit pas un contour (gradient local au-dessus de celui mesuré sur le bord), et la référence ne s’écarte des couleurs du décor que de 18 sur un bord uniforme (fond blanc), davantage quand le bord montre lui-même un dégradé (projecteur, vignettage). Écarts en luminance + chrominance ; contour affiné sur l’image nette (frange d’anticrénelage rattachée au côté le plus proche) ; interstices étroits du décor (sous les bras) rendus au fond. Refus motivés : image vide, ou sujet qui remplit le cadre (couverture > 97 %, plus de 60 % du pourtour, ou les quatre côtés) ; l’écran dit lequel. Les règles de vue mal étiquetée ne visent que les personnages et créatures (type de sujet transmis par l’intention 3D) : un « profil » qui a les proportions et la silhouette de la face (rapport 0,85–1,18 et IoU normalisée ≥ 0,6) est écarté, et un profil plus large que 0,82 × la face (même seuil que l’audit `audit_multiview_consistency` du producteur FLUX.2 pour un personnage) ne peut qu’amincir le relief, jamais l’épaissir ni l’incliner. Un objet garde son vrai profil, même aussi large que la face ou plus (vase, tambour, casque, chaise). Reconstruction : silhouette de face, épaisseur et décalage avant/arrière de chaque rangée lus sur le profil (le sens du profil est décidé par les couleurs : le bord qui ressemble à la vue de face est l’avant ; sans vue de dos, convention du rôle `droite`/`gauche`), sinon relief gonflé d’après la distance au contour, parois complétées entre échantillons de profondeurs éloignées pour un volume plein, couleurs de la face et du dos ; le nuage converge au moment où les vues arrivent. Le GLB intermédiaire ou final est lu complet (en-tête GLB vérifié, nouvel essai s’il est en cours d’écriture), puis matérialisé de bas en haut avec un matériau holographique (Fresnel, balayage) ; ses couleurs et textures réelles apparaissent à l’étape « Matériaux », son animation éventuelle est jouée à l’étape « Animation », et le maillage final se verrouille 2,6 s avant le viewer. Les pièces STL mesurées de l’ingénierie utilisent leurs points échantillonnés. Sans donnée : l’émetteur seul. La jauge de l’émetteur suit les étapes terminées. Rendu en préférence GPU basse consommation, ≤ 60 i/s (≤ 30 au-delà de 300 000 triangles), arrêté quand l’onglet est caché ; budgets de 32 000 points (14 000 sur mobile). La vue « Nuage » de `HolographicSplatLoader` utilise le même hologramme. Ce nuage est une prévisualisation reconstruite, pas le maillage final.

**Mesures sur données réelles du dépôt.** Le banc rend les vues face, profil et dos du vrai modèle riggé `application/public/aurora-avatar.vrm` (36 470 triangles), les reconstruit avec le code de production, puis compare le nuage à 24 022 points tirés sur la vraie surface. Avec face + profil + dos : distance nuage→modèle médiane 0,70 % de la hauteur (90ᵉ centile 1,76 %), modèle→nuage médiane 0,92 % (90ᵉ centile 2,40 %), IoU de silhouette de face 0,89 à 0,92 selon les exécutions et de profil 0,902, pour des plafonds de mesure de 0,92 et 0,93–0,94 obtenus en projetant de la même façon les vrais points de surface (tirés au hasard à chaque exécution) ; le sens du profil est retrouvé par les couleurs (marge de vote 0,7). Avec la face seule, l’IoU de profil tombe à 0,78. Avant le décalage par rangée et les parois, l’IoU de profil de l’enveloppe n’était que de 0,57 : la mesure a révélé ce défaut, corrigé dans cette évolution. La vraie référence de personnage `application/public/fairy/natsu.png` (détourée) produit un hologramme en relief, et le VRM se matérialise entier dans l’écran 3D. Ces mesures valent pour ces données, rendues sans éclairage complexe ; elles ne remplacent pas un essai sur les vues produites par FLUX.

**Vraies générations depuis une demande (banc).** `scripts/real-gen/run-live.mjs` (`npm run real-gen:live`) pilote l’écran de génération avec un producteur réel : pour chaque demande, de vraies vues sont générées et chaque événement réel (chargement du modèle, essai, début de vue, pas de diffusion k/N, vue prête, fin) est relayé à l’écran. Le banc mesure la latence entre l’événement et son affichage, l’accord de l’hologramme avec les vues générées, la justesse du temps restant lu à l’écran chaque seconde (comparé au temps qui restait vraiment, sur les runs disposant déjà de trois vraies générations d’historique) et la calibration calculée par l’application elle-même. Producteur par défaut, `comfy-flux2` : il appelle `flux_reference_synth.synth_multiview`, le producteur de références FLUX.2 du pipeline 3D serveur (FLUX.2-dev GGUF via ComfyUI, même graphe que `createFlux2Workflow` du module 3D frontend, contrats de vue, audit de turnaround et essais du producteur). `aurora_3d_pipeline.py` lui passe un prompt reformulé ; le banc lui passe la demande brute et son type de sujet (« demande::character » dans `AURORA_REAL_GEN_REQUESTS`), qui active l’audit et les essais propres aux personnages. Les pas de diffusion sont lus sur le websocket de ComfyUI (client minimal en bibliothèque standard, reconnexion automatique, interruptions rapportées dans les preuves) ; les rôles des vues sont enregistrés avec les fichiers, ce qui permet de réévaluer l’hologramme sur des vues FLUX.2 (`AURORA_REAL_GEN_REUSE=1`). `npm run test:real-gen` vérifie contre un ComfyUI simulé que le graphe soumis est bien le graphe FLUX.2 de production (UnetLoaderGGUF, Flux2Scheduler, SamplerCustomAdvanced, profils « exact … 90 degree »), que les pas arrivent pendant chaque vue, dans l’ordre face, dos, gauche, droite, et qu’une coupure du websocket est reconnectée et rapportée. Ce conteneur n’a ni GPU ni poids FLUX.2 : le banc y a utilisé le remplaçant `sd-turbo` (SD-Turbo sur CPU, 4 pas, 512 px), qui produit de vraies images depuis la demande mais n’est pas le modèle d’Aurora — FLUX.2 reste le modèle image ; SD-Turbo n’a été ajouté à aucune dépendance de l’application et n’a été installé que dans un environnement jetable du conteneur.

**Résultats observés sur 7 vraies générations (12 novembre 2026, SD-Turbo CPU, 3 vues de 4 pas par demande, 242 à 288 s par demande, médiane 252 s, CPU partagé avec le rendu WebGL logiciel).** Latence entre l’événement réel du producteur et la vue affichée : médiane 144 ms, 90ᵉ centile 265 ms ; aucune navigation ni erreur de page pendant la mesure. Temps restant : pendant les trois premiers runs, l’écran affiche « Estimation en préparation », puis une borne basse « ≥ … (étape en cours mesurée) », jamais de compte à rebours inventé ; sur les runs 4 à 7, qui disposent de trois vraies générations d’historique, 969 lectures de l’écran (une par seconde) donnent un écart médian de 8,3 % au temps qui restait vraiment (erreur relative rapportée à max(réel, 10 s)), un 90ᵉ centile de 29 %, un écart absolu médian de 9,5 s, et le temps réel tombe dans l’intervalle affiché dans 72 % des lectures. La calibration calculée par l’application elle-même (prédiction notée toutes les 10 s, comparée à la fin réelle, bornes basses des trois premiers runs comprises) indique 72 prédictions, écart médian 14,9 %, 67 % dans l’intervalle, et s’affiche à l’écran dès le 4ᵉ run. Hologramme, réévalué avec le code final et le type de sujet de chaque demande : les 7 demandes donnent un hologramme reconstruit depuis leurs vues (robot, chaise avec son parquet en socle, dragon, lampe articulée, astronaute, théière, et pour la 7ᵉ la roue que SD-Turbo a dessinée au lieu d’un casque) ; l’accord de silhouette de face entre le nuage et la vue générée vaut 0,93 à 0,98 (0,75 à 0,94 avec la segmentation d’origine) — accord avec la silhouette extraite par le même code, pas une vérité terrain. Les objets utilisent leur vrai profil (accord de profil 0,77 à 0,91) ; pour le dragon et l’astronaute, dont le « profil » SD-Turbo est un trois-quarts plus large que 0,82 × la face, le profil ne sert qu’à amincir ; les vues « dos » en gros plan et le profil de la lampe, qui remplissent le cadre, sont écartés et l’écran dit pourquoi. Sur la capture prise pendant un vrai run, la réplique du personnage ne correspondait pas à l’étape (Atlas « sculptait » pendant la génération des vues) : le choix au prorata entre 6 étapes et 4 répliques est remplacé par une réplique par étape pour chaque module, sans annonce de résultat avant la fin (test ajouté). Une revue adverse multi-agents de cette évolution a confirmé des défauts de la première réécriture de la segmentation (sujets coupés par deux bords effacés, sujets pâles absorbés par la dérive de la référence, découpes alpha et gros plans refusés, profils d’objets jetés) : ils sont corrigés et chacun a son test à vérité terrain. Preuves : `scripts/audit/cycle-03-generation-screen/` (synthèse JSON, 1 786 lectures ETA horodatées, vues générées, captures des hologrammes et de l’écran pendant un run).

**Personnages.** Chaque module a son personnage, avec les noms du § 12.1 : Lyra, Iris, Glyph, Cinéma, Sumi, Atlas, Sage, Phantom, Sovereign ; la Voix reçoit **Écho** et Cowork **Navi** (nouveaux personnages distincts ; voix TTS et style vocal inchangés). Silhouette, palette, accessoire tenu et geste de travail sont propres à chacun ; huit états (`idle`, `thinking`, `working`, `checking`, `waiting`, `asking`, `success`, `error`) suivent l’état réel, et la réplique affichée est celle de l’étape réellement en cours (une par étape). Cinéma (orange) et Sovereign (or) n’ont plus la même couleur ; `ProjectsPanel` reprend ces couleurs. La barre V1 et `AuroraAgentMascot` affichent ce personnage local au lieu d’avatars partagés ou distants ; la barre V1 et l’en-tête V4 le montrent dans l’état réel des jobs du module (en file, préparation, travail).

**Personnages dans les scènes en temps réel — 15 novembre 2026.** Le plein écran de génération monte les personnages articulés 2D de la maquette au-dessus des effets existants. Le passage en travail ou en vérification déclenche un déplacement borné et un geste. Le rendu conserve la partie de l’image située au-dessus des épaules et s’arrête au repos. Sumi se place selon la pointe que la scène Dessin calcule. Poly se déplace dans le cadre du véritable hologramme. Image héberge également son personnage dans la chambre de diffusion. Si le contexte WebGL échoue à l’initialisation, la scène Canvas animée reprend dans le même cadre ; le résultat Image réel reste visible lorsqu’il arrive.

Le poste Code affiche les fragments écrits et les sorties de validation du run courant. La vue standard les transmet à l’écran de génération ; les peaux qui utilisent `codeStreamStore` utilisent son flux et ses événements typés. Le clavier reflète le texte reçu ; ouvrir Code ou Console change uniquement la vue. Les deux interfaces Cowork utilisent leurs événements réels et le fil projet pour animer Navi et le spécialiste concerné, afficher le rendu de la mission quand il existe ou donner accès au résultat de la recherche ou de la commande. L’ensemble de l’équipe est visible pendant la mission. Il n’existe aucun bouton de lecture dans ce parcours : le délai anti-flash est calculé depuis le début de la session, même quand des mises à jour rapprochées arrivent.

Le changement porte sur le frontend commun au natif et au web/tunnel. Le CLI n’a pas d’écran animé. Le coût est celui de onze WebP et des données d’articulation locales, avec un seul personnage généralement actif et une déformation plafonnée à environ 30 images/s. Les réglages de mouvement réduit désactivent ces déplacements. Aucun changement de modèle, de progression ou d’exécution. Le critère de validation est la conservation des phases et des résultats reçus, avec présence automatique des personnages, affichage du flux Code et maintien d’un rendu sur appareil sans WebGL. Les scénarios visuels utilisent les événements du banc ; ils ne démontrent pas une nouvelle génération moteur ni un parcours distant complet.

**Preuves observées dans ce conteneur.** `npm run test:fx` : 48 tests réussis (18 estimation et calibration ; 20 reconstruction et segmentation, dont à vérité terrain le projecteur, le mur + sol, le personnage sombre sur le fond noir imposé par l’interface, le sujet coupé par un, deux ou trois bords, le buste, les sujets pâles sur fond blanc, le gros plan serré, la découpe alpha cadrée au contenu, l’interstice sous le bras, le tambour qui garde sa profondeur et les profils de personnage ou d’objet ; 10 règles de synchronisation, dont la couverture des étapes de 19 producteurs réels, l’étape 3D qui ne recule pas et une réplique par étape). `npm run test:real-gen` : 2 tests (graphe FLUX.2 de production, pas ComfyUI relayés, websocket coupé puis reconnecté ; ComfyUI simulé). `python3 -m unittest tests_agi.test_blender_locator` : 8 tests. `npm run test:fx:visual` (Chromium, WebGL logiciel SwiftShader, banc `scripts/fx-harness/`) : 12 scénarios réussis — 88 rendus de personnages distincts, reconstruction depuis trois vues, matérialisation d’un GLB exporté par three.js, verrouillage final puis fermeture, file avec attente calculée, absence de compte à rebours sans historique, réduction du chat, absence d’écran pour une opération de 200 ms, fidélité mesurée sur le vrai VRM avec seuils, hologramme de la vraie référence, matérialisation du vrai VRM, absence de débordement sur Pixel 7. `tsc --noEmit` et `vite build` réussissent ; `test-project-admission-cancel.mjs` réussit. `test-managed-runtime.mjs` reste bloqué sous Node 22.23 avant comme après la modification (il annonce Node 24).

**Non établi.** Ce conteneur n’a ni GPU, ni ComfyUI, ni poids FLUX/TRELLIS/Hunyuan, et aucun dossier du PC n’y était exposé : aucun essai sur un vrai pipeline 3D/FLUX, WebView Tauri, téléphone physique ou trajet tunnel. Les chiffres du banc valent pour SD-Turbo sur CPU, dont les durées sont régulières ; avec FLUX.2 sur le PC (chargement des poids, encodeur texte sur CPU, pression VRAM, essais de l’audit de turnaround), la justesse doit être remesurée avec `npm run real-gen:live` (producteur `comfy-flux2` par défaut), et la calibration intégrée la mesure de toute façon à chaque génération réussie. Une segmentation par couleur ne sépare pas un sujet d’un sol de même teinte : la chaise en chêne garde son parquet en socle, la lampe argentée sa table blanche, et un objet blanc éclairé aussi clair que le fond perd sa zone de reflet. L’interface impose un fond noir uni aux références de personnages (`shouldForceBlackBackdrop`) et le producteur multivue Python un fond blanc : sur scène synthétique, un personnage très sombre (cheveux à 15, armure à 20 sur un fond à 4) reste séparé à 0,93 d’IoU (0,30 avec la segmentation d’origine), mais aucune vraie vue FLUX.2 n’a été segmentée ici ; pour des photos quelconques, un détourage appris (rembg, déjà utilisé côté serveur) serait nécessaire. La chaîne CPU réelle `auto_rescue_mesh.py` a tourné sur le VRM décimé (1,25 à 1,6 s, durée dominée par le démarrage de Python ; la densité complète dépasse la mémoire du conteneur) : trop court pour juger une estimation, donc non utilisé comme preuve. La précision de l’estimation sur les vraies missions 3D/FLUX.2 du PC sera mesurée et affichée par la calibration dès les premières générations réussies ; seuls les chiffres du banc ci-dessus existent à ce jour. La qualité perçue des personnages n’est pas mesurée. La segmentation suppose un fond séparable ; sinon l’hologramme reste à l’émetteur et le dit. Le catalogue `architecture_catalog.json` n’est pas régénéré ici : il inclut les dépôts voisins absents de ce clone et présentait déjà une dérive antérieure ; `--check-code` signale donc aussi les nouveaux fichiers de cette évolution (`generationTiming.ts`, `fxPhases.ts`, `hologramSources.ts`, `HologramStage.tsx`, tests et banc).

### 1.38 Module Image : dérive FLUX.2 corrigée, synchronisation sur les nœuds ComfyUI réels, chambre de diffusion — 13 novembre 2026

**Problème signalé.** « un vase en forme de coeur avec inscriptions rayen » a produit un flacon transparent en forme de cœur avec une personne. Ce n'était ni un vase ni l'inscription demandée.

**Causes prouvées dans le code (reproduites avec les vraies sources, avant correction).**
1. Avec une image précédente affichée et aucune image jointe, `parseImageIntent` classait la demande en `add_element` (en `text_edit` pour « fais-moi un vase… avec l'inscription… », car `GENERIC_EDIT_PATTERN` contient « fais »). Le hook partait alors du rendu précédent comme référence, au lieu de créer un nouveau vase.
2. `detectSubjectToResearch` prenait « Rayen » pour un **personnage principal**. Le module cherchait alors une image web de la demande et repartait de la première trouvée (`denoise` 0,40, d'où le flacon de parfum). Il cherchait aussi l'apparence de « Rayen » : c'est ainsi que la description d'une personne entrait dans le prompt. La vue Manga lançait cette recherche web pour **toute** création.
3. Le prompt positif FLUX.2 contenait `buildPromptContractBlock` (« Avoid / negative traits: … plastic airbrushed skin, wax face, deformed anatomy, extra fingers ») et `buildImageAutocorrectionContract` (« HUMAN PHOTO PRESERVATION: preserve the original person identity, face structure, shoulders… », actif dès qu'une image était affichée). L'encodeur Mistral‑3 lit ces mots comme du contenu à dessiner. Le préréglage « realistic », la consigne photoréaliste et l'expansion d'objet parlaient de peau humaine même pour un objet.
4. La traduction lexicale donnait « a vase into forme de coeur with inscriptions rayen » (`en` → `into`, forme non traduite). Le négatif interdisait « text, logo » alors qu'une inscription était demandée, et l'expansion LLM reprenait les sujets des messages précédents.

**Correction (même code pour le natif et le web/tunnel, appliquée aussi à la vue Manga, au CLI `image_cli.mjs` et, par un portage Python, au CLI de missions).**
- `utils/inscriptionText.ts` : le texte à écrire (inscription, écrit, gravé, prénom, au nom de, guillemets) est extrait. Il est retiré avant la recherche de sujet : un prénom gravé n'est plus recherché comme personnage. Il devient un texte exact du prompt et n'est plus interdit par le négatif.
- `parseImageIntent(…, { referenceIsPreviousOutput })` : une demande qui crée un nouveau sujet (« fais-moi un… », « un vase… ») reste une création. Elle ne retouche le rendu affiché que si elle le désigne (« cette image », « modifie », « ajoute », « écris … sur la pancarte »…). Une image jointe garde le comportement d'édition.
- `services/imageSubjectFidelity.ts` détermine, sans LLM : l'objet et sa catégorie exacte (le vase est décrit comme « open-topped vessel », avec les catégories voisines bottle/flask/flacon en négatif), la forme (« heart-shaped »), la matière, la couleur, le texte exact, et si une personne ou un animal est demandé.
- Pour une création, `buildFaithfulCreationPrompt` assemble le prompt positif dans cet ordre : sujet verrouillé, description développée et contrôlée, contraintes positives, puis demande d'origine en français, que Mistral‑3 lit. Il ne contient plus de liste « à éviter » ni de contrat de retouche humaine. Le vrai prompt négatif (`CFGGuider`) reçoit personne, mains et animal (pour un objet seul) et les catégories voisines.
- L'expansion LLM est refusée si elle invente une personne ou un animal, perd l'objet, le change de catégorie ou omet le texte. La description déterministe la remplace. Le contexte de conversation n'est plus donné à une création neuve.
- La traduction gère formes, matières et inscriptions. Les consignes photoréalistes et le préréglage « realistic » ne parlent de peau que pour un sujet humain.
- CLI de missions (`agi_core/mission_agent.py` → `image_module_engine.py` → `human_prompt_director.direct_prompt`) : `python-services/image_subject_fidelity.py` porte les mêmes règles. Le verrou est placé devant le prompt existant, qui garde la demande verbatim, et les termes propres à la demande vont au négatif ; un texte demandé n'y est plus interdit. `tests_agi/test_image_subject_fidelity.py` compare Python et TypeScript sur 15 demandes : même résumé, même phrase de verrou, même négatif. Ce contrôle s'exécute quand Node est présent, comme dans la CI « mission-contracts ».
- Compromis : aucun coût mémoire ou GPU ; un lexique d'objets fini (≈ 50 noms), présent en deux langages et tenu aligné par le test de parité. Un objet hors lexique garde le prompt contrôlé et la demande d'origine, mais pas de garde de catégorie. Une scène (paysage, rue) ne reçoit pas d'interdiction de figurants.

**Synchronisation chargement ↔ étapes réelles.** Avant, seul le message `progress` était lu, pour toute exécution ComfyUI. Pendant le chargement du modèle de 20 Go et l'encodage du prompt sur CPU, l'écran restait sur « Diffusion en cours ». Les tuiles d'une super-résolution étaient comptées comme des pas de diffusion, et une édition Kontext était ramenée à l'étape 3.
- `generationFx/comfyStages.ts` (règles pures) classe chaque nœud **réellement exécuté** (`executing`) d'après son `class_type` dans le graphe soumis : file, chargement des poids, encodage du prompt, diffusion (pas k/N du seul nœud échantillonneur), décodage VAE, super-résolution (tuiles), enregistrement. Un message tardif ne fait pas reculer l'écran.
- `useImageViewLogic` enregistre chaque graphe soumis (`registerComfyRun`, avec l'étape Diffusion ou Kontext). Les messages d'un autre `prompt_id` sont ignorés.
- Seuls les pas et les tuiles nourrissent la vitesse de l'estimation : les jalons ne sont pas une vitesse.
- `comfyProgress.ts` se reconnecte, essaie aussi le WebSocket de l'origine de la page (web/tunnel ; relais `/ws` non vérifié) et conserve les aperçus latents binaires quand le serveur en envoie.

**Chambre de diffusion (nouvelle scène image).** `ImageStudioPanel.tsx` et `DiffusionStage.tsx` sont rendus en WebGL three.js, dans un chunk chargé seulement pour l'image (21 kB), à 60 i/s au plus, sur le GPU basse consommation, avec une densité réduite sur mobile. La scène montre uniquement des données de la génération en cours :
- les mots de la demande, dont le sujet et le « texte exact », absorbés au moment réel de l'encodage ;
- le flux des poids pendant le vrai chargement ;
- une plaque latente dont le grain suit la courbe du planificateur au pas réel (approximation affichée comme telle), avec la grille des patchs et une onde à chaque pas reçu ;
- l'aperçu latent réel de ComfyUI s'il est transmis, sinon rien d'inventé et l'écran le dit ;
- un cadran avec un cran par pas réel ;
- l'image finale révélée patch par patch.

Le pipeline affiche la durée observée de chaque sous-étape, « s/pas mesuré » et la diffusion restante calculée sur ces seules mesures. Une sous-étape absente du graphe reste « non exécutée ».

**Preuves dans ce conteneur.**
- `npm run test:image-fidelity` : 8 tests sur la demande réelle, l'édition explicite conservée, le prénom non recherché, la traduction, le prompt positif sans indice humain et le négatif, le refus d'une expansion qui dérive, une personne demandée laissée libre, et la parité hook/Manga/CLI.
- `npm run test:fx` : 53 tests, dont 5 nouveaux pour `test-comfy-stages.mjs` sur le vrai graphe `createFluxWorkflow`.
- `npm run test:real-gen` : 2 tests.
- `python3 -m unittest tests_agi.test_image_subject_fidelity tests_agi.test_image_prompt_contract` : 5 + 9 tests ; `tests_agi.test_plan_continuity` : 6 tests (avec `aiohttp` installé dans un environnement jetable).
- `npm run test:fx:visual` : 13 scénarios, dont « image studio », qui rejoue une vraie séquence de messages ComfyUI sur le graphe de production avec aperçus binaires et le message d'un autre rendu ignoré.
- `tsc --noEmit` et `vite build` réussissent.

**Non établi.** Aucune génération FLUX.2 réelle n'a été faite ici (ni GPU, ni ComfyUI, ni poids). L'effet sur l'image produite doit être vérifié sur le PC avec la demande du vase. La présence d'aperçus latents dépend de l'option `--preview-method` du serveur ComfyUI. Le relais WebSocket `/ws` par le tunnel n'a pas été essayé. La qualité perçue de la nouvelle scène n'est pas mesurée.

### 1.39 Réunion du poste local et de GitHub sur `main` — 14 novembre 2026

**Constat mesuré.** Le dossier `/home/juan/AuroraIA`, d'où l'application est lancée, était resté sur le commit `4baddbd` : 76 commits de retard sur `origin/main`, avec 368 fichiers modifiés et non commités (travail du 19 octobre au 8 novembre). L'hologramme, les écrans de génération synchronisés (§ 1.37) et la correction de dérive du module Image (§ 1.38) étaient publiés sur GitHub mais absents du poste : c'est la cause de « l'hologramme n'est pas présent » et de « tout n'est pas sur le main ».

**Réalisé.** Instantané du travail local (`934972d`, étiquette locale `sauvegarde/local-avant-fusion`), puis fusion de `origin/main` (`9b206b4`) et du README et de la licence ajoutés le jour même (`36666fd`). Quarante-trois fichiers en conflit résolus. L'état d'exécution `auto_rl/state/`, les preuves locales de l'activation MCP et les vues d'organisation faites de liens symboliques (`interface/*`, `mcp/<domaine>/*`) sont ignorés, pas versionnés. La réorganisation locale de la racine est conservée : `audit/`, `tools/`, `kaggle_sync/`, `_design/` vivent sous `scripts/`, les lanceurs Windows sous `scripts/ops/` (leurs chemins `%~dp0` sont corrigés), l'extension Chrome sous `interface/extension/extension_chrome/`. Cinq scripts d'audit écrasés par ce déplacement sont restaurés.

**Arbitrages.**
- Chiffres jamais mesurés : la version locale du registre des modèles renforcés, du rapport avant/après et des barres de modèle affichait des valeurs écrites en dur (« 70,66 → 98,40 », métriques de rig, « Champion Matrice 7-Spécialistes »). La version de GitHub, qui n'affiche que le mesuré ou « non mesuré », est retenue. Sur ce poste, `get_reinforced_overview()` rend les 12 modules en `candidate_not_promoted` : aucun adaptateur n'a franchi la porte de promotion, le modèle de base sert partout.
- `auto_rl/kaggle_multi_module_testbench.py` produisait des tenseurs aléatoires présentés comme poids entraînés (`torch.randn((32, 256)) * 0.02`) ; il reste retiré et `cloud_worker` échoue avec la raison réelle.
- La porte d'audit `judge_independent_holdout_evidence` n'a plus qu'une définition (`agi_core/judge_ratchet.py`) ; `agi_core/anti_hallucination_guard.py` la réexporte et le test vérifie l'identité des deux chemins d'import.
- Intention du module Image : les deux contrats sont conservés (verrou de sujet et création neuve de GitHub, référence explicite et direction de style du poste). Les deux côtés décident encore par listes d'expressions ; le remplacement par une lecture structurée de la demande reste à faire.

**Défauts déjà présents dans le travail local, révélés par les suites puis corrigés.** Sur le poste, 15 tests échouaient avant la fusion ; la branche GitHub n'en avait aucun.
- `bridge_server._ext_default_model` comptait le swap (64 Go) comme capacité et retenait des poids de 51 Go sur une machine de 30 Go de RAM et 16 Go de VRAM. Un modèle doit maintenant tenir dans RAM + VRAM mesurées.
- `cli_doctor` : cache matériel initialisé à 0 alors que l'horloge monotone peut être plus basse que la fenêtre ; `ts` vaut désormais `None` avant la première mesure.
- `mesh_taubin.taubin_smooth` annonçait un succès après avoir ramené toute la surface à sa position d'origine. La réparation des plis est bornée à 5 % des sommets (`MAX_CLAMPED_VERTEX_FRACTION`), le résultat dit ce qui a été épinglé, et un test couvre la réparation locale.
- `livraison_organisee` : le matériau du fichier « géométrie seule » était teinté et lu comme une couleur ; il est strictement neutre.
- `auto_rl/strategy.py` : le délai du chien de garde avait été porté à 7 200 s pour tous les modules ; seul le 3D garde la valeur longue.
- `pbr_cartography.py` utilisait `re` sans l'importer.
- Deux tests énonçaient un contrat faux ou incomplet et sont réécrits : un module n'est servi « renforcé » qu'après promotion officielle ; un sous-agent qui n'a exécuté aucun outil concret est refusé par l'audit de rigueur.

**Vérifié le 14 novembre sur le poste (Linux, Python 3.12, Node 24).** `pytest tests_agi tests_auto_rl` : 873 réussis, 2 ignorés ; `tsc --noEmit` : aucune erreur ; `npm run test:image-fidelity` : 8/8 ; `npm run test:fx` : 53/53 ; `doc_master.py` et `--check-code` : concordants après régénération du catalogue (2 470 sources).

**Non établi et défauts connus.**
- Les deux tests ignorés de `tests_agi/test_unbounded_styles_and_3d_agi_orchestrator.py` : l'un compare des seuils à la sortie d'un LLM local vivant (verdict variable), l'autre révèle que `pbr_cartography` laisse à 0 la métallicité des veines dorées. Les modules `universal_style_engine.py` et `pbr_cartography.py` décident par mots du prompt et par seuils de couleur ; ils sont à reprendre.
- `application/python-services/representative_judge_oracle.py` compte 41 498 lignes, dont des juges propres à un sujet (cœur imprimable, vase bicolore) ; il n'est importé par aucun chemin de production.
- Aucune génération réelle n'a été rejouée après la fusion ; le build web et le binaire natif doivent être reconstruits et l'application relancée pour que l'interface fusionnée soit celle que l'utilisateur voit.
- La CI GitHub (Ubuntu, Windows, macOS) n'a pas encore tourné sur l'arbre fusionné.

### 1.40 Coffre animé, conversation sans troncature, module Code sans faux zéro — 14 novembre 2026

Défauts signalés par l'utilisateur, causes mesurées puis corrigées dans les moteurs natifs (aucun correctif propre à un sujet).

**3D — « coffre avec une animation d'ouverture » (run du 13/11 : six coffres côte à côte qui oscillent).** Trois causes : (1) la phrase entière, mouvement compris, servait à chercher, juger et synthétiser la référence : une planche de sprites « Chest animation » (six stades d'ouverture) était la réponse la plus fidèle aux mots, et TRELLIS l'a reconstruite ; (2) rien ne comptait les exemplaires du sujet ; (3) `motion_intent_bpy_runner.bake_mechanical_simple` fait osciller le maillage entier de ±15°, et un échec de cuisson était recouvert par une piste « harmonique » factice déclarée réussie.
- `application/python-services/lecture_demande.py` : lecture structurée par le modèle local (contrat validé, réponse hors contrat signalée comme indisponible) en sujet au repos, mouvement et nombre d'exemplaires. `run_pipeline` l'applique une fois par run ; le mouvement lu dans la demande d'origine pilote toujours l'animation.
- `photo_rectifier.mesurer_instances` : composantes majeures du détourage dont les silhouettes normalisées se recouvrent (miroir compris) = exemplaires d'une même forme ; une image qui en montre plus que la demande est refusée. Mesuré : la planche du 13/11 donne 6 exemplaires (95 % du masque, recouvrement 0,97), quatre références réelles d'un seul sujet donnent 1. Le juge VLM et la recherche de l'interface (`threeDReferenceSupport`, `referenceVisualResearch`) refusent aussi planches et séquences et cherchent le sujet au repos.
- `application/python-services/articulated_motion.py` : plan cinématique lu par le modèle (sémantique seulement), couture mesurée le long de l'axe de la pièce (arêtes vives orientées, section, rupture de couleur, accroche sur l'arête exacte), découpe exacte avec UV, fermeture des coupes et cavité d'un contenant (couleur mesurée sur les texels), charnière ajustée sur le bord de coupe ou choisie par collision, amplitude bornée par une grille d'occupation, export d'un nœud par pièce avec animation de nœud, porte de vérification qui relit le fichier. Une pièce qui n'occupe pas tout un côté est refusée avec la raison. `motion_intent_baker` y envoie les mouvements d'une pièce par rapport à une base (décision issue du plan) ; la route d'animation de l'interface et le pipeline transmettent la demande ; le pipeline ne recouvre plus un refus par une piste factice.
- **Preuve sur génération réelle par le pipeline natif** (`aurora_3d_pipeline.py --prompt "coffre avec une animation d'ouverture"`, run `coffre_articule_11141807`) : référence = un seul coffre fermé ; maillage TRELLIS de 463 966 faces ; plan : couvercle, charnière arrière, 105°, contenant ; couture à 62 % de la hauteur ; axe le long de la largeur sur l'arête arrière ; amplitude bornée à 104° par collision ; revérification indépendante : seule la pièce mobile est animée, déplacement 0,72 de la diagonale, dérive de l'axe 0, pénétration 0. Rendus f3d à t = 0, 1, 2 s et de profil : `application/output/3d/conversations/coffre_avec_une_animation_d_ouverture_coffre_articule_11141807/coffre_articule_11141807/apercus/f3d_ouverture_*.png`.

**Module Code — « note de 0/100 » et « je ne peux pas continuer ».** Le détecteur d'excuse du modèle s'appliquait à chaque fichier livré : une phrase d'erreur imprimée par un programme (« je ne peux pas diviser par zéro ») classait le projet entier comme un refus (score 0, validation en échec, boucle de correction sur un refus inexistant). Seul un fichier de prose peut désormais être un refus, et seulement si la livraison ne contient aucun code ; mesuré sur une calculatrice réelle : 0 → 100. Une demande de suite qui ne livre rien ne vide plus le projet : il reste affiché et sert de base au tour suivant. L'écran de génération synchronisé suivait un magasin alimenté par la seule interface V1 : la vue Code par défaut le pilote maintenant depuis le job réel du runtime géré.

**Conversation — précision, profondeur, suivi, jetons.** L'historique entier partait avec une fenêtre fixe de 32 768 jetons ; au-delà, Ollama coupe le début du prompt, les instructions en premier. `application/src/services/conversationContextBudget.ts` lit le profil du modèle (`/api/show` : contexte d'entraînement, cache KV par jeton en ne comptant que les couches à attention complète des architectures hybrides — 68 Kio/jeton pour le modèle principal qwen35), fixe un plafond soutenable (budget de cache réglable, 6 Gio par défaut), estime les jetons avec un rapport recalibré sur `prompt_eval_count`, garde instructions et demande entières et remplace les échanges les plus anciens par un résumé abrégé explicite. La vue V4 affiche une jauge jetons utilisés / fenêtre / plafond machine / maximum du modèle. Recherche web : 3 requêtes × 6 résultats × 4 pages lues, 4 × 8 × 6 pour une question complexe ou une recherche forcée (contre 2 × 5 × 3).

**Plateforme et CI.** 109 noms indéfinis dans les modules de routes du pont (91 dans les routes vidéo et voix) répondaient HTTP 500 à l'appel ; corrigés et interdits par `tests_agi/test_no_undefined_names.py`. `tests_agi/test_python_310_syntax.py` interdit la syntaxe f-string propre à Python 3.12 (un module ne s'importait pas sur 3.10 et l'audit des sous-agents laissait passer un travail sans outil) ; un audit qui ne peut pas tourner refuse désormais. `start-aurora.sh` ne lance le serveur des modèles renforcés que si un adaptateur est promu (aucun ne l'est). `scripts/ops/restart_bridge.sh` relance le pont avec son environnement et refuse pendant un travail.

**Image — décision création / retouche par compréhension.** `application/src/services/imageRequestUnderstanding.ts` lit la demande avec l'image affichée ou jointe et les demandes précédentes ; une lecture sûre tranche, une demande ambiguë fait poser la question par l'écran de génération, un modèle injoignable laisse la règle par expressions. Mesuré avec le modèle local : « je la veux de nuit sous la pluie » et « mets-lui un collier rouge » étaient lues comme des créations par les expressions, comme des retouches par la compréhension (confiance 0,98).

**Visionneuse 3D.** `application/three_d_library.py` et `/api/3d/projects` regroupent les fichiers par génération (titre = demande de l'utilisateur, vignette tirée des aperçus, livrable par défaut animé s'il existe, animation lue dans le GLB) ; `ThreeDLibraryPanel` les affiche avec recherche en tête de la vue 3D. Le viewer était étiré à la hauteur des panneaux latéraux (canevas de 952 × 2 949 px, modèle hors écran) : il a maintenant une hauteur liée à la fenêtre. La caméra cadre le modèle lui-même à son vrai chargement (et non la scène avec la grille, sur un minuteur), et le curseur d'animation pose le modèle même en pause. Vérifié dans l'interface réelle.

**Contrôle du bureau (computer use).** `application/python-services/desktop_control.py` : capture PIL, souris et clavier par XTest via `ctypes` (aucune installation), localisation d'un élément par le modèle de vision local, activation explicite `AURORA_DESKTOP_CONTROL=1`, combinaisons système refusées, journal d'audit avec empreintes d'écran. Outils MCP `desktop_capture`, `desktop_locate`, `desktop_act` dans `mcp/hub.py`. Vérifié : pointeur déplacé d'un pixel et ramené par XTest, horloge localisée à ~10 px.

**Vérifié le 14 novembre.** `pytest tests_agi tests_auto_rl` : 888 réussis, 2 ignorés (avant le moteur articulé) ; 18 tests du moteur articulé ; `npm run test:fx` 54/54, `test:image-fidelity` 8/8, `test:reference` 5/5, `test:code-continuity` 5/5, `test:conversation-context` 5/5 ; `tsc --noEmit` sans erreur.

**Non établi et limites.**
- Module vidéo : retiré de l'interface le 28 août (commit `7209251`) ; la vue `VideoView.tsx` revenue avec la fusion n'est branchée nulle part. Poids présents : Wan 2.2 TI2V-5B (utilisable), HunyuanVideo 1.5 (licence excluant l'UE). Sa reconstruction est un chantier distinct.
- Moteur articulé : pièces partielles (un tiroir parmi plusieurs, un bouton) non prises en charge ; couture plane perpendiculaire à un axe de l'objet ; sur le coffre réel la couture est retenue par l'énergie (pas d'arête vive nette à accrocher) et le loquet reste entièrement sur le corps.
- Conversation : le budget de cache par défaut (6 Gio) n'est pas mesuré sur la mémoire libre réelle à l'instant de l'appel ; le résumé des anciens échanges est un abrégé déterministe, pas une synthèse par le modèle. Aucun essai réel de longue conversation n'a encore été mené dans l'interface.
- Module Image : la décision création / retouche reste fondée sur des expressions régulières (deux jeux fusionnés) ; une lecture structurée de la demande contre la session, avec question de clarification, reste à faire.

### 1.41 Module 3D : penser l'assemblage en ingénieur — pièces, liaisons et fixations — 14 novembre 2026

Défaut signalé : « penser aux pièces dont on a besoin et surtout comment les fixer, coller, attacher pour les rassembler — cette partie est trop appauvrie ».

**Constat sur le code existant.** `engineering_mesh.py` découpe un maillage en morceaux imprimables reliés par des pions (un seul type de raccord) ; `engineering_project.py` empaquette des STL déjà faits ; la mission `engineering_design_api.py` demande au modèle d'écrire lui-même tout le code CAO, les fixations n'existant que dans sa consigne ; `engineering_connections.py` et `engineering_insertion.py` contrôlent des emplacements et trajets qu'il faut leur fournir. `python-services/mechatronic_cad_architect.py`, `engineering_assembly_enhancer.py` et `project_3d_agi_orchestrator.py` décident par mots-clés (« main », « turbine », « drone », « tourelle ») avec des boîtes de coordonnées figées ; les « vis M3 » y sont une phrase dans la nomenclature et le « 0,0000 mm³ certifié » n'est pas mesuré. Le nouveau moteur ne s'appuie sur aucun de ces trois modules (ni retirés ni corrigés ici).

**Moteur natif d'assemblage (aucune règle propre à un sujet).**
- `application/engineering_standards.py` : tables ISO 261/262 (pas, perçage, noyau), ISO 273 (passages), ISO 4762/10642/7380/4017 (têtes, longueurs commercialisées), ISO 4032, ISO 7089, ISO 2338, DIN 7997, DIN 68150, aimants N42, inserts à chaud (valeurs fournisseur à vérifier) ; matières (densité, module, résistances, déformation admissible d'un clip, famille de soudage) ; jeux par procédé (FDM, résine, SLS, usinage, découpe de plaque, menuiserie, tôlerie, moulage) ; capacités estimées (charge d'épreuve ISO 898-1, arrachement EN 1995 éq. 8.40a hors domaine pour d < 6 mm, cisaillement de filet, aimants par pression de Maxwell ±50 %, crochet en porte-à-faux ε = 1,5 y h / l²) ; conformité d'un article à sa norme.
- `application/engineering_assembly.py` : graphe pièces/liaisons, motifs polaires et linéaires (ce qui se pose sur une pièce répétée et se centre sur elle est répété ; centré sur une pièce unique, il reste unique), décomposition d'un bac selon le procédé (imprimé ou moulé d'un bloc ; en bois, plaque ou tôle : cinq panneaux, vis et tourillons seulement si la tranche les admet, sinon collage), épaisseur de paroi non précisée remplacée par une épaisseur commerciale (panneau ≈ 1/15 de la plus petite dimension, tôle, deux parois minimales d'impression) et consignée dans les hypothèses, une pièce plus grande qu'une instance d'un motif reste unique et se centre sur le motif, placement par contact dans le repère local de la pièce de référence, interfaces mesurées sur les faces planes des solides (contact ou face à face avec écart).
- `application/engineering_mates.py` : un générateur par liaison, usinages sur LES DEUX pièces. Vis : bois (DIN 7997, avant-trou selon l'essence), insert à chaud (pièce imprimée démontable), autotaraudeuse, taraudage, filets existants d'un composant acheté avec platine de renfort quand son motif déborde de la pièce fabriquée, bossages quand les pièces sont écartées, vis aux coins d'un composant sans motif déclaré (signalé). Boulon-écrou à travers une pile (écrou noyé dans une empreinte si la pièce est imprimée). Emmanchement (tourillons collés ou goupilles serrées, serrage inscrit au registre). Colle (aire mesurée, adhésif selon les matières). Soudure (cordons d'angle sur les arêtes rentrantes, mêmes familles seulement). Queue d'aronde glissée (pente selon la matière). Aimants (le moins possible, taquet intérieur quand la tranche est trop étroite). Clip (crochet dimensionné sur la déformation admissible, fenêtres dans la paroi). Charnière à nœuds alternés avec broche ISO 2338 (axe à un rayon hors des faces, âme de chaque nœud depuis la face de sa pièce). Replis justifiés (clip dans du pin → aimant), évitement des zones déjà occupées, rôles déduits (tête du côté le plus mince, tenon sur la pièce posée), aucun usinage d'un composant acheté hors de ses trous déclarés, fermeture d'une pièce articulée toujours sans outil.
- `application/engineering_assembly_checks.py` : solides fermés d'un seul tenant ; interférences comparées au registre des serrages voulus (volume mesuré ≈ volume annoncé) ; articles conformes ; ligament autour de chaque trou ; corps rigides et cinématique ; débattement des charnières mesuré par rotation et collision ; gamme de montage par recherche avec retour arrière (une pièce ne se monte qu'en appui sur une pièce déjà posée, de bas en haut, apportée depuis l'extérieur de la pièce de base ; translations balayées, contraintes d'axe des goupilles, becs de clip tolérés, accès outil sur 40 mm) ; vue éclatée sans recouvrement ; masse, centre de gravité, stabilité.
- `application/engineering_assembly_export.py` : STL par pièce, glTF Y-up en mètres, un nœud par pièce, nœud pivot par charnière avec `extras.aurora_liaison` et `extras.aurora_articulation` (schéma `aurora.articulation.v1` du moteur articulé), une seule animation `montage_puis_mouvement` (vue éclatée → montage dans l'ordre de la gamme → ouverture et fermeture), `eclate.glb`, coupe par une fixation, rendus f3d (assemblé, éclaté, arrière, dessous, ouvert, coupe) ; relecture indépendante du GLB.
- `application/engineering_requirements.py` : lecture de la demande par le modèle local en pièces, fonctions, matières, procédés, positions par contact et liaisons justifiées, contrat validé et renvoi des écarts au modèle (dont un essai à blanc des liaisons), modèle choisi pour tenir dans RAM + VRAM libres.
- `application/engineering_assembly_pipeline.py` : orchestration et CLI (`python -m application.engineering_assembly_pipeline --demande "…"`), sorties `application/output/3d/assemblages/<titre>_<date>_<id>/` (`modele/assemblage.glb`, `modele/eclate.glb`, `pieces/`, `quincaillerie/`, `apercus/`, `DOSSIER.md`, `rapport.json`, `exigences.json`, `journal/`). Verdict « conforme » seulement si tous les contrôles passent.

**Raccordements.** Route `POST /api/3d/assembly` et `GET /api/3d/assembly/<id>` (`application/engineering_assembly_api.py`, un travail à la fois, processus séparé, reçus persistants) enregistrée par `routes/asset_bp_routes.py`. `lecture_demande.py` rend un champ `conception` (demande de pièces, fixations ou fonctionnement mécanique) ; `aurora_3d_pipeline._conception_assemblage` confie alors la demande au moteur au lieu de reconstruire une image (désactivable par `AURORA_3D_ASSEMBLAGE=0`), et rend la main au pipeline visuel si le moteur juge la demande hors de sa portée. La consigne de la mission d'ingénierie décrit le moteur. La bibliothèque 3D nomme « Vue éclatée » le fichier éclaté ; la vue 3D affiche les étapes de montage lues dans le GLB et place l'animation sur l'étape cliquée (vérifié dans l'interface réelle).

**Constats mesurés en chemin.** Avec Ollama 0.31.1 et `orcarouter/Qwen3.8-27B-Uncensored`, `"think": false` fait ignorer le schéma passé dans `format` (réponse en prose) ; sans ce paramètre le schéma est respecté après réflexion. Sur ce poste (modèle partagé entre GPU et CPU), un tour avec réflexion a pris 6 à plus de 30 minutes (budget de jetons parfois épuisé avant le JSON) contre environ 1,5 minute sans réflexion : la lecture rapide (JSON demandé par la consigne, validé puis réparé) est le défaut, `AURORA_ASSEMBLAGE_REFLEXION=1` rend la réflexion et le schéma imposé. `qwen3-vl:8b-instruct` ne tient pas ce contrat (quincaillerie déclarée comme pièces). ComfyUI au repos gardait environ 22 Go de modèles en RAM : libérés par son API `/free`, file vide, pour charger le 27B.

**Preuves sur demandes réelles en français (pipeline natif complet, modèle local `orcarouter/Qwen3.8-27B-Uncensored`, 14 novembre).** Chaque dossier contient `exigences.json` (lecture du modèle), `journal/lecture_exigences.json` (tours et écarts renvoyés), `rapport.json`, `DOSSIER.md`, `modele/assemblage.glb`, `modele/eclate.glb` et les rendus f3d `apercus/f3d_0*.png` regardés un par un.
- « une boîte en bois avec un couvercle à charnière et un loquet » → `application/output/3d/assemblages/une_boite_en_bois_avec_un_couvercle_a_ch_11142306_ebaec4/` : lecture en 2 tours ; chêne, parois de 8 mm (fond et angles collés, trop minces pour une vis dans la tranche), couvercle débordant ; 2 charnières à 5 nœuds rapportés collés et broches ISO 2338 Ø4×40, 105° retenus, libre jusqu'à 110° au balayage ; le clip demandé est refusé (le chêne ne fléchit pas) et remplacé par 2 paires d'aimants Ø10×5 N42 sur taquets collés ; tous les contrôles conformes.
- « un boîtier imprimé en 3D pour une carte électronique, avec un couvercle clipsé et la carte vissée sur des plots » → `application/output/3d/assemblages/un_boitier_imprime_en_3d_pour_une_carte__11142303_4c4fa1/` : lecture en 2 tours ; PLA, 2 crochets (ε = 1,2 % pour 1,5 % admissible, effort d'emboîtement 16 N), carte à trous de passage M3 80×60 → 4 vis ISO 7380 M3×6 dans des inserts M3×4 posés sur bossages, fond intact sous les logements (coupe f3d) ; conforme.
- « un châssis de drone quadrirotor avec quatre supports moteur » → `application/output/3d/assemblages/un_chassis_de_drone_quadrirotor_avec_qua_lecture_2225_relue/` : lecture du modèle du run de 22 h 25 (`journal/lecture_exigences_run_2225.json`, refusée alors par un défaut du moteur sur les motifs, depuis corrigé) reconstruite par le pipeline natif : plateau aluminium 120×120×4, 4 bras en X ramenés à 139,5 mm pour garder l'entraxe de 150 mm sans chevauchement, blocs supports taraudés M2,5 en bout de bras, 8 boulons ISO 4762 M4×16 + rondelles + écrous (plaques de 4 mm trop minces pour un taraudage) ; conforme. **Les essais de bout en bout en un seul run n'ont pas encore abouti pour le drone** : une lecture n'avait qu'un bras (contrôles conformes mais demande non respectée → contrôle de fidélité des quantités ajouté), une autre vissait les hélices sur les moteurs (liaison du fabricant entre deux achats ajoutée), la dernière plaçait une batterie plus haute que son logement (refus justifié du moteur). La lecture rapide du modèle reste la partie la plus variable.

**Ce que les lectures réelles ont révélé et qui a été corrigé à la source** (chaque cas rejoué ensuite sur la lecture du modèle) : nœuds de charnière détachés quand le couvercle déborde ; vis et tourillons dans des tranches trop minces ; aimants sans place dans une tranche de 6 mm (taquet) ; nœuds et taquets impossibles à tailler dans un panneau (pièces rapportées collées) ; épaisseur de paroi non remplie par le modèle (épaisseur commerciale consignée) ; plaque posée « en l'air » avant les bras ; supports répétés tournant autour du premier bras et bras se chevauchant au centre (entraxe conservé, bras raccourcis) ; vocabulaire libre (« Aluminium 7075-T6 » lu comme du PLA) ; trous déclarés d'une carte pris pour des filets ; interface choisie sur un chant au lieu de la grande face ; logement d'insert qui perçait le fond (désormais contrôlé) ; clip dimensionné à 100 % de la déformation admissible (80 %) ; « quatre supports moteur » lus avec un seul bras (contrôle de fidélité des quantités).

**Vérifié le 14 novembre.** `tests_agi/test_engineering_assembly.py` : 30 tests (graphe, motifs, décomposition, placement, usinages sur les deux pièces, registre de serrage, clip, charnière exportée, queue d'aronde, soudure, collision, normes, gamme, fermeture sans outil, achat jamais usiné, lecture et réparation, aiguillage du pipeline, route du pont dans un vrai processus) ; `tsc --noEmit` sans erreur ; liste des étapes vérifiée dans la vue 3D réelle (serveur Vite). Suite complète : voir le commit.

**Non établi et limites.**
- Capacités (vis, colle, soudure, aimants, clips) : estimations de conception avec coefficients explicites ; aucun essai physique.
- Formes de base limitées (bloc, cylindre, tube, bac, équerre), orientées autour de la verticale ; pas de profils quelconques, de pièces courbes, ni de charnière à lames achetée (la charnière est à nœuds, rapportés en bois).
- Gamme de montage par translations rectilignes ; pas de trajet avec rotation ; la déformation n'est tolérée que pour les becs de clip déclarés.
- La lecture rapide (sans réflexion) varie d'un essai à l'autre : un plan faux est refusé et renvoyé au modèle, mais il peut épuiser ses tours (voir les dossiers `lecture_refusee_*`).
- Composants achetés : enveloppes et motifs supposés par le modèle, à vérifier sur la fiche du fabricant.
- La route `/api/3d/assembly` et le libellé « Vue éclatée » exigent un redémarrage du pont pour être servis.
- Suite (5 décembre) : premier passage fiabilisé, voir §1.51.

### 1.42 Module 3D : animation ON = sujet au repos, couleurs du générateur intactes, mouvement toujours livré — 15 novembre 2026

Défaut signalé sur « natsu Dragneel qui cours », animation activée : personnage reconstruit directement en pleine course, déformé, textures absentes, aucun dossier `mouvement/`. Exigence : une pose neutre (T/A) quand l'animation est activée, la pose demandée seulement en statique, et une règle valable pour tout sujet et tout mouvement.

**Causes mesurées sur le run** (`application/output/3d/conversations/natsu_dragneel_cours_058bb36b-dd3c-46c4/juan_bike_1794697494055/`) :
- `lecture_demande.py` a rejeté la réponse du modèle (sujet de 190 caractères : tenue rouge inventée et « posture dynamique de course ») sans seconde chance ; la phrase entière, mouvement compris, est partie vers la référence.
- L'interface synthétise elle-même la référence et demandait à FLUX de « ne jamais remplacer une pose demandée par une pose neutre » ; le pipeline, appelé avec `--defer-motion`, ignorait que l'animation était activée. Le retrait des verbes de mouvement par liste (`court|marche|danse…`) laissait passer « qui cours ».
- `pbr_cartography.enhance_mesh_and_pbr_cartography`, appelé après chaque export TRELLIS.2, repeignait l'albédo (projection de la référence, propagation de couleurs par composante, veines d'« or » par seuil de teinte, branches `samourai`/`kintsugi`/hibou) et la carte ORM par seuils de couleur. Même référence relancée sans cette retouche (`AURORA_PBR_CARTOGRAPHY=0`) : gilet noir, pantalon blanc, écharpe à damier corrects au rendu f3d. Texels sombres 31,7 % (brut) contre 2,1 % (livré) ; tons peau 21,9 % contre 80,9 %.
- La porte qualité a refusé deux tirages identiques (même image, même géométrie) ; l'interface lève alors une erreur avant l'étape d'animation, d'où l'absence de `mouvement/`.
- File 3D bloquée derrière une réservation expirée : `_frontend_workers_idle` comptait comme travail en cours tout processus Python lancé depuis `python-services/`, y compris les serveurs MCP résidents (`aurora_3d_mcp.py`).

**Corrections à la source (aucune règle propre à un sujet).**
- `lecture_demande.py` : champ `corps_articule` (être qui s'anime par son propre corps : membres, colonne, queue, nageoires, ailes) ; consigne « sujet nommé par les mots de la demande, aucune apparence ajoutée, l'apparence d'un personnage connu se retrouve sur de vraies images » ; une correction unique renvoyée au modèle avec la règle enfreinte avant de déclarer la lecture indisponible ; sortie CLI sur une ligne JSON.
- `aurora_3d_pipeline.py` : option `--animation auto|on|off` et `reference_selon_animation()` — ON : la référence montre le sujet avant son mouvement et un corps articulé reçoit `REST_POSE_CUES` (pose de repos formulée pour toute anatomie : membres droits écartés du corps, rien qui se touche, bras ≈ 45° pour un bipède) ; OFF : la pose ou l'action demandée reste le sujet du rendu statique ; `auto` : comportement antérieur pour les appelants muets. La liste de verbes est supprimée.
- Interface (`ModelView.tsx`, `services/threeDRequestReading.ts`, `services/threeDIntent.ts`) : animation ON → lecture de la demande par `lecture_demande.py`, description FLUX et contrat de référence au repos (`restStateRulesEn`), vérification de la référence contre le sujet au repos, `--animation on|off` transmis au pipeline. L'étape d'animation est factorisée (`bakeRequestedMotion`), écrit dans `mouvement/mouvement_couleurs.glb` et tourne aussi pour un maillage refusé par la porte, avec l'avertissement.
- `pbr_cartography.py` : mode par défaut `fidele` — albédo, géométrie et rugosité du générateur intacts ; seule la loi F0 des conducteurs s'applique (aucun métal courant ne réfléchit moins d'environ 50 % : métallicité nulle sous une luminance linéaire de 0,25, pleine au-dessus de 0,45), avec la calibration globale existante (×0,52, plafond 135). L'ancienne voie reste accessible par `AURORA_PBR_CARTOGRAPHIE=heuristique`. `aurora_trellis_wrapper.py` : `AURORA_PBR_CARTOGRAPHY=0` saute l'appel.
- Pont : chaque travail porte `AURORA_BRIDGE_JOB` (hérité par ses sous-processus) ; seule cette marque signale un travail détaché à `_frontend_workers_idle`.
- Plusieurs sujets dans une demande (« Zig la hyène qui court et Sharko le requin qui nage ») : `trellis_multi_character.merge_character_glbs` exporte aussi chaque personnage à sa place exacte (`exporter_personnage_place`, nœud racine échelle + translation de la fusion) ; le pipeline les livre dans `modele/personnages/` (champ `personnages` du résultat). `application/python-services/animation_multi_sujets.py` répartit la phrase entre ses sujets (modèle de langage), reconnaît chaque personnage sur sa découpe et son appui (vision, attribution biunivoque, ordre de mention annoncé comme supposition), anime chacun avec son mouvement par `semantic_animation`, recale chaque résultat sur la boîte du personnage placé (peau évaluée au repos, squelettes en centimètres compris) et compose un seul GLB dont les pistes forment une seule animation. Un sujet qui échoue reste statique dans la scène et l'échec est rapporté. L'interface y passe dès que le pipeline livre au moins deux personnages.
- Un nouvel essai après un refus de la porte change de graine (`AURORA_PERFECTION_TIRAGE`).

**Vérifié.** `tests_agi/test_animation_rest_pose.py` (8 tests : correction unique de la lecture, ON/OFF/repli, objet sans pose de repos, prompt de référence, couleurs conservées et loi F0) ; `tests_agi/test_animation_multi_sujets.py` (7 tests : composition et décalages d'indices, une animation commune, boîte au repos d'un squelette à l'échelle 0,01, recalage, attribution biunivoque, répartition de la phrase, sujet en échec laissé statique) ; lecture réelle par le modèle local de cinq demandes (personnage, deux personnages, coffre, fontaine, loup) : sujet, mouvement et `corps_articule` justes, Natsu lu après correction ; `npm run test:rest-reference` (fuite de l'action dans l'identité reproduite sur la phrase réelle, identité reconstruite au repos, contrat à N sujets).

**Essai réel par l'interface web (bouton Animation ON), « Zig et Sharko en version réaliste : Zig la hyène qui court et Sharko le requin qui nage »**, run `application/output/3d/conversations/zig_sharko_version_zig_168220a6-33de-4571/juan_bike_1794717743024/` :
- quatre essais précédents ont chacun révélé une cause corrigée ci-dessus (lecture expirée sous charge mémoire, identité portant l'action, vues régénérées par le contrat « une entité », personnages supprimés par la fusion puis par le rangement, attribution vision inversée) ; l'interruption d'un run par « Arrêter la génération » supprime son dossier ;
- référence et quatre vues : les deux personnages debout au repos (`references/`) ; reconstruction individuelle des deux personnages, porte qualité 100/100, `modele/personnages/personnage_{1,2}.glb` livrés à leur place ;
- rendu f3d (`apercus/f3d_controle/planche_modele.png`) : textures du générateur intactes (pelage tacheté, peau bleu-gris et ventre blanc, shorts rayés) ;
- animation par sujet (`mouvement/mouvement_couleurs.glb`, 2 peaux de 52 os, une animation de 4 s, 312 pistes ; rapport `mouvement/animation_multi_sujets.json`) : après le correctif d'attribution, « Zig court » et « Sharko nage » attribués par la vision et animés ; amplitudes mesurées sur le fichier composé : hanches de Zig ±40°, genoux ±35° ; bassin de Sharko pivoté de 178°, membres jusqu'à 91° ; rendu f3d à t = 0, 1, 2, 3 s (`apercus/f3d_controle/planche_animation.png`). L'animation corrigée a été rejouée avec le module natif sur les personnages livrés de ce run ; l'essai inversé est gardé dans `mouvement_essai_inverse/`.

**Non conforme (verdict de l'utilisateur, 15/11/2026) : ce ne sont pas les personnages demandés.** Les références sont synthétisées par FLUX à partir d'une description TEXTUELLE de l'identité : « réaliste » a produit une hyène tachetée réelle et un requin générique, tous deux avec le même short rayé, au lieu de Zig et Sharko de la série Xilam. La porte qualité a noté 100/100 parce qu'elle compare le modèle à cette référence synthétique, pas à de vraies images des personnages. La chaîne pose de repos → reconstruction séparée → animation par sujet fonctionne, mais sur de mauvais sujets.

**Limites constatées.** Sharko nage au ras du sol : aucune eau n'est composée avec le mouvement d'un sujet. Zig court sur place (pas de translation de la racine). La boîte « au repos » d'un modèle animé est mesurée à la pose écrite dans le fichier (premier instant), ce qui peut biaiser l'échelle du recalage pour une pose très allongée. Les quatre vues FLUX coûtent environ dix minutes chacune sur ce poste (run complet ≈ 1 h 30). Le mouvement humanoïde passe par HY-Motion, dont la licence exclut l'Union européenne (voir la note de licences). L'indicateur d'étape de l'écran de chargement se désynchronise après une reconnexion au pont.

### 1.43 Point d'étape 3D : identité nommée, milieu, contrat de demande — 15 novembre 2026

Diagnostic multi-agents contre-vérifié (4 enquêtes + 4 vérifications, plan dans le journal de session) après le verdict « ce ne sont pas les personnages demandés, et pas d'eau ».

**Causes établies.** L'identité d'un personnage connu venait de dictionnaires écrits en dur (`CANONICAL_CHARACTER_LORE` dans `cognitivePromptDirector.ts`, un second dans `agi_core/prompt_intelligence.py`), en partie faux ; aucune image réelle ne conditionnait ni ne jugeait les vues (l'ancre de face était retirée en silence par le pont faute d'être dans le dossier d'entrée de ComfyUI) ; la recherche d'images de l'interface recevait le sujet en français, mutilé par un découpeur ASCII ; « réaliste : … » était mal découpé ; la porte de perfection ne voyait pas la vue de face (5 images envoyées, 4 gardées) ; pour le milieu, aucun schéma ne lisait le milieu qu'implique un mouvement, tout le code eau/gaz était sauté après HY-Motion (`aurora_3d_pipeline.py`, garde `not hymotion_bvh`), la consigne était réduite à « Sharko nage » et le recalage posait tout sujet au sol.

**Livré et actif.**
- Contrat de demande v2 (`lecture_demande.py`, schéma `aurora.lecture-demande.v2`) : par sujet `nom`, `nomme`, `nature`, `nature_en`, `clause` (copie exacte), `mouvement`, `mouvement_en`, `milieu{matiere, relation, justification}` ; `style{texte, cible}` séparé ; validation des copies exactes (sans accents ni casse), énumérations fermées, cohérence relation/matière, une correction renvoyée au modèle ; `--sortie`. Lu en réel sur 5 demandes (`application/output/3d/essais/contrat_demande/20261115_135838/`). L'interface l'écrit dans `journal/contrat_demande.json` et le passe au pipeline (`--contrat`) et à l'animation.
- Animation par sujet (`animation_multi_sujets.py --contrat --sujet`) : consigne = clause entière, `mouvement_en` transmis au moteur (`semantic_animation.animate_existing(..., mouvement_en=)`), nature dans la description ; attribution reprise du juge quand elle existe.
- Milieu (`milieu_scene.py`, `echantillon_animation.py`) : volume liquide fermé écrit en glTF pur (2 cibles en quadrature, une animation, transmission/ior/volume, `extras.aurora_milieu`) autour du volume balayé par le nageur, nageur écarté des sujets au sol, `porte_milieu` (immersion pondérée par l'aire sur ≥ 24 instants, intrusion, surface animée, ≤ 4 cibles) ; activé dès que le contrat dit liquide/gaz, sinon composition simple. Essai réel CPU sur les fichiers du run Zig et Sharko : `application/output/3d/essais/milieu/20261115_142426/` (porte rouge sur l'ancienne livraison, verte sur la recomposition ; Sharko déplacé de +0,70 m pour ne pas chevaucher Zig).
- Verdicts honnêtes : `semantic_review` et `physical_validation` « non évalués » dans la voie HY-Motion ; la porte de perfection juge la référence + une planche 2×2 des quatre angles ; `vlm_judge` signale tout sous-échantillonnage ; clause de style arrêtée aux deux-points (Python et TS).

**Identité par de vraies images : fusionnée et activée par défaut (15/11/2026, demande explicite de l'utilisateur).** Dossier d'identité par accord d'images réelles (`identite_visuelle.py`, `modeles_locaux.py`), consigne d'identité (`reference_identite.py`), synthèse FLUX.2 multi-références (`flux_reference_synth.py`), juge d'identité contre les ancres avec cliquet séparé (`juge_identite.py`). Étape `_reference_par_identite` du pipeline active sauf `AURORA_IDENTITE_IMAGES=0` ; délégation de l'interface active (`IDENTITY_FROM_REAL_IMAGES = true` dans `ModelView.tsx`) pour tout sujet nommé sans photo jointe. Défauts de relecture corrigés avant l'activation : l'identité passe par les pixels des ancres et jamais par du texte (aucun attribut, couleur, vêtement ni « corps nu » écrit, plus d'absence de vêtement dans le négatif : un attribut fuyait d'un sujet à l'autre et « aucun vêtement visible » pouvait signifier « non observé ») ; une seule ancre par sujet (« image k = sujet k » exact) ; copies envoyées à ComfyUI rangées sous `.aurora/identite/_envois` (ignoré par git, hors arborescence servie) ; le juge ouvre des copies PIL avant `modeles_locaux.embed_images` ; découpes aplaties sur blanc avant le vote vision ; `essais_votes` < 3 refusé ; dans `identite_visuelle`, la silhouette d'un sujet se compare aux autres identités et non à ses propres images ; les raisons du juge, renvoyées au rendu suivant comme « CORRECTIONS », renvoient aux ancres sans recopier les attributs lus (vêtements, plan du corps). Trouvé par l'essai réel du 15/11 : un rendu que ComfyUI terminait en erreur (ici « CUDA out of memory », un modèle Ollama rechargé pendant le rendu) n'était jamais « completed » et `poll_history` attendait les 1800 s du délai en silence ; il lève désormais `JobFailedError` avec le nœud et le message, et `synth` libère ComfyUI et Ollama puis re-soumet une fois quand la cause est la mémoire (`tests_agi/test_flux_job_echoue.py`). Essai de bout en bout de l'étape (dossier → rendu FLUX.2 conditionné par une ancre par sujet → juge), `application/output/3d/essais/identite/20261115_1610_bout_en_bout/` : le rendu ≈ 10 min ; Sharko sort reconnaissable (dos gris, ventre blanc, sourire denté, debout, mais sur la queue alors que les ancres ont des jambes) ; Zig sort en hyène tachetée générique, sans le museau long, la truffe noire ni la crinière de la hyène brune des ancres (similarité DINOv2 aux ancres 0,09 contre 0,41 pour Sharko). Le juge l'avait accepté par 2 votes contre 1 : l'axe « identité » se juge désormais à l'unanimité quel que soit le pas du cliquet (`AXES_UNANIMES`), et le même rendu rejugé est refusé pour Zig, accepté 3/3 pour Sharko (`journal/rejuge_unanime.json`). Passer l'identité d'un personnage de dessin animé dans une version réaliste reste la partie difficile : avec une seule ancre par sujet, l'a priori de FLUX pour l'espèce l'emporte. Tests : 107 réussis sur les cinq fichiers de la chaîne ; dossier réel établi pour les deux sujets de l'essai Zig et Sharko (`application/output/3d/essais/identite/20261115_152950/planche_identite.png`). Les dictionnaires de noms restent à retirer de tous les modules.

**Milieu pour un sujet seul.** Un seul sujet dont le contrat dit liquide ou gaz passe désormais par `animation_multi_sujets.py` (`singleSubjectInMedium` dans `threeDRequestReading.ts`, option `mediumSubject` de `bakeRequestedMotion`) au lieu de l'animation simple, qui le faisait nager dans le vide. Essai réel sur le Sharko animé du run précédent : volume fermé, immersion 1,00 sur 49 instants, porte verte, rendu f3d à 0 s et 1 s (`application/output/3d/essais/milieu/20261115_154419_nageur_seul/planche_nageur_seul.png`). Seule la relation « liquide + immergé » est construite ; « à la surface », « dans l'air » et le gaz sont rapportés « lus, non construits » et la porte refuse.

**HY-Motion.** Gardé pour le mouvement humanoïde sur décision de l'utilisateur (usage personnel, non commercial). La licence lue ligne à ligne exclut le territoire de l'Union européenne quel que soit l'usage : risque connu de l'utilisateur, ne pas retirer le moteur sans sa demande.

**Ce que le module 3D fait de façon fiable aujourd'hui.** Objets, personnages et créatures depuis le texte ou une photo (TRELLIS.2, textures du générateur conservées), plusieurs personnages reconstruits séparément et livrés chacun à sa place, pose de repos quand l'animation est activée et pose demandée en statique, rig et animation humanoïde, animation par sujet avec son propre mouvement, objets articulés (coffre, charnière), assemblages d'ingénierie (pièces, liaisons, quincaillerie normalisée), eau autour d'un nageur, bibliothèque et visionneuse, planches f3d.

**Ce qui reste difficile, mesuré.** Identité des personnages connus : la chaîne est active et tourne de bout en bout, mais un personnage de dessin animé demandé « en version réaliste » peut sortir en individu générique de son espèce (Zig) ; le juge le refuse désormais, ce qui peut arrêter le run après trois essais ; nage « sur place » (pas de translation de la racine) ; sujets sans jambes (requin réaliste, serpent) et quadrupèdes mal servis par le rig humanoïde ; émissions (feu, fumée, vapeur, spray) : le code existe (Houdini pyro, cartes de fumée) mais n'est pas composé avec un sujet animé et f3d n'applique que 4 cibles de morphing ; liquides dans un récipient, versés ou en éclaboussure : non construits ; matières par zone (métal, verre, tissu, fourrure en fibre) : un seul matériau par personnage ; translation de la racine et collisions entre sujets ; scènes et mondes composés depuis une phrase (voir § 1.44 : intérieurs, villes et paysages désormais construits d'un bloc) ; la référence 3D d'un run complet coûte ≈ 1 h 30 sur ce poste (4 vues FLUX ≈ 10 min chacune) ; HY-Motion, utilisé pour l'humanoïde, est exclu en UE par sa licence (gardé par décision de l'utilisateur).

### 1.44 Moteur de scènes « monde » : intérieurs complets, villes, paysages depuis une phrase — 15 novembre 2026

**Pourquoi.** Cartographie contre-vérifiée (4 agents, journal de session) : « un intérieur de maison complet, salon cuisine chambre » devenait trois pièces générées chacune comme un objet isolé (FLUX « un seul objet, aucun meuble » puis TRELLIS) et posées en ligne par `scene_compose_bpy` (relation `next_to` = à droite de la boîte englobante), sans mur commun, porte ni meuble ; « une ville » donnait « les rues », « les immeubles » et « le parc » en trois blocs alignés ; aucune scène composée n'était jugée ; les ~330 scripts `proc_*.py` / `build_*.py` sont des scènes écrites à la main pour un seul sujet, appelées par rien. Demande de l'utilisateur : diversifier les scènes (intérieur de maison complet, ville, etc.).

**Architecture (`application/python-services/monde/`).** Lois générales, aucun sujet nommé :
- `ir.py` (conventions : mètres, glTF Y en haut, sol XZ, objets construits face vers +Z, pose = lacet puis translation, UV en mètres), `vocabulaire.py` (vocabulaires fermés aux dimensions réelles : 69 matériaux, 54 catégories d'objets, 13 fonctions de pièce avec leurs meubles typiques, 12 relations de disposition, 8 styles d'architecture, zones urbaines, trames, biomes, reliefs), `geometrie.py` (primitives à UV en mètres et normales lissées par angle), `export_gltf.py` (un nœud par pièce et par objet en translation/rotation/échelle, donc animable ; fusion par matériau pour villes et forêts), `rendu.py` (planches f3d : plan orthographique, vues aériennes, rasante ; éclairage HDRI ; une HDRI absente est signalée).
- `materiaux.py` : textures PBR procédurales répétables à l'échelle réelle (couleur, occlusion-rugosité-métal, normales) pour les 69 matériaux ; façades à une travée par étage, les fenêtres tombent sur les étages.
- `meubles.py` : 54 générateurs paramétriques (meubles, électroménager, sanitaires, mobilier urbain, véhicule, arbres par essence avec allométrie, buissons, rochers), quatre styles de mobilier, budgets de triangles.
- `plan.py` + `disposition.py` : plan d'un logement (emprise depuis les surfaces, découpe selon les adjacences, couloir si nécessaire, portes sur murs partagés formant un arbre couvrant depuis l'entrée, fenêtres en façade des pièces de jour, murs percés, linteaux, allèges, huisseries, vitrages, vantaux pivotant sur leurs gonds, plafonds à part, maquette coupée à 1,2 m) ; disposition par recherche en profondeur sur des poses tirées des relations, contraintes dures mesurées sur les emprises (dans la pièce, sans chevauchement, faces dégagées, battements de portes et fenêtres libres, chaque objet accessible depuis une porte), échecs rendus avec leur raison.
- `ville.py` + `paysage.py` : réseau de rues par trame, îlots zonés tenant les parts demandées à ± 15 %, parcelles, bâtiments par zone et style (toits plats, terrasses, deux pans, quatre pans, mansardes), rivière avec quais et ponts, trottoirs, marquages, passages piétons, lampadaires, arbres d'alignement, voitures ; relief fractal périodique avec érosion, lac/rivière/mer, sol selon pente et altitude, végétation en disques de Poisson aux densités du biome.
- `programme.py` : le LLM local écrit un programme typé (`aurora.programme-scene.v1`) depuis la phrase ; validation déterministe (clés fermées, bornes, adjacences connexes, citations exactes, habitabilité), un tour de correction, sinon « indisponible » ; loi de complétude (une pièce complète reçoit ses meubles typiques, les demandés l'emportent). Mesuré en réel : 19 programmes valides sur 19 (18 du premier coup), 20 à 120 s.
- `composer.py` (programme → construction → export → f3d → porte → journal) et `porte.py` (porte mesurée : tout compte dur doit valoir zéro, une mesure absente n'est jamais un succès, un rendu f3d vide ou surexposé refuse ; seuils sur une famille de cliquet séparée `modele/renforce/judge_ratchet_monde.json` qui ne durcit que sur une livraison acceptée). Les mesures d'un intérieur sont recalculées depuis les instances livrées (`disposition.mesurer_instances`, `plan.verifier_plan`).

**Routage.** Le contrat de demande gagne un champ fermé `lieu` (interieur | ville | nature | null, justifié par les mots exacts de la demande, `lecture_demande.py`) ; lu en réel : « intérieur de maison complet » → interieur, « un requin qui nage » → null, « une ville moderne… » → ville. L'interface (`ModelView.tsx`, `requestsAPlace`) confie alors le lieu au pipeline sans dessiner l'image FLUX de toute la scène (≈ 10 min jamais utilisées) et sans cuire d'animation de personnage ; le pipeline (`aurora_3d_pipeline.py`, avant l'étape d'identité, `AURORA_MONDE=0` pour l'ancien chemin) appelle `monde.composer.composer_depuis_demande` et livre `modele/scene_monde.glb`, `modele/scene_maquette.glb` (intérieur), `apercus/planche_scene.png`, `journal/scene_monde.json`.

**Essais réels (rendus f3d inspectés, `application/output/3d/essais/monde/`).** Par le vrai point d'entrée du pipeline, « un intérieur de maison complet, salon cuisine chambre, réaliste » : 2 min 17 s au total (lecture, programme LLM ≈ 90 s, composition 18 s), porte acceptée, 0 chevauchement, 0 porte bloquée, rien d'inaccessible (`pipeline/20261115_maison/`). Composition depuis les programmes du LLM : maison 7 pièces, 39 meubles posés sur 40 (une chaise de cuisine refusée avec ses raisons), 23 s ; village médiéval au bord d'une rivière (95 bâtiments, 2 ponts, parts de zones à 8 % près), 9 s ; forêt de conifères en montagne avec un lac (567 arbres, aucun dans l'eau), 10 s ; tous à 0 % de blanc pur.

**Visite à pied (15/11/2026).** Bouton « 🚶 Se balader » du viewer (`ModelView.tsx`) : la caméra devient les yeux d'un marcheur (`src/services/sceneWalk.ts`, logique three.js pure, rayons accélérés par three-mesh-bvh ; `src/components/SceneWalkController.tsx`). Hauteur d'yeux 1,62 m, rayon de corps 0,28 m ; un mur arrête et on glisse le long (rayons à 0,40 / 0,95 / 1,50 m, une surface dont la normale monte au-dessus de 0,6 est un sol) ; marches ≤ 35 cm, gravité, saut ; l'eau se traverse ; les portes s'ouvrent à l'approche (vantaux pivotant sur leurs gonds, `angle_ouverture_rad` dans les extras glTF) ; F = vol libre pour les grands espaces ; touches physiques (ZQSD en AZERTY, WASD en QWERTY). Sans capture de la souris (refusée par certains navigateurs et WebView), un clic active quand même la visite et l'on regarde en glissant. La maquette reste la vue par défaut ; la visite charge la scène complète (`livraison.scene_visite`, ou la voisine `scene_monde.glb` d'une maquette ouverte depuis la bibliothèque) et part du point `depart` écrit par le composeur (derrière la porte d'entrée, sur un trottoir central, ou sur un replat sec). Deux pannes trouvées en l'essayant : les extras des nœuds n'étaient pas exportés (0 sur 223) ; et three.js r183 lit `userData.pivot` comme un pivot, si bien que « charniere » donnait une position NaN à chaque porte (`export_gltf.CLES_RESERVEES`). Vérifié : 7 tests Node, dont une marche de 90 s dans une vraie maison générée (jamais sortie, portes ouvertes), et dans l'application (bundle construit, viewer en vue subjective, déplacement au clavier). La distance d'orbite maximale suit la taille du modèle (fixée à 50 m, une ville ne se voyait pas en entier).

**Mondes à visiter (15/11/2026, `monde/univers.py`).** Une demande de ville est livrée comme un monde (`AURORA_MONDE_VILLE_SEULE=1` rend la ville seule) : (1) la ville s'installe sur un replat, entourée d'une campagne vallonnée (prairie, arbres) qui la déborde de 30 % de chaque côté et rejoint son sol en pente douce, sans passer dessous (un terrain glissé sous la ville recouvrait le lit de sa rivière) ; (2) les maisons les plus proches du départ deviennent visitables : programme de pièces tiré de la surface au sol, plan et meubles par les briques intérieures, plan tourné pour que la porte d'entrée regarde la rue (un quart de tour si la parcelle l'exige), volume du bâtiment ajusté au logement et coiffé de sa toiture (drapeau `Batiment.visitable` : plus d'enveloppe dessinée) ; (3) départ dehors, à 4 m de la porte de la première maison. Les végétaux dispersés par centaines sont décimés à 35 % (`univers.alleger`, UV et normales refaites) : le feuillage pesait 1,2 M de triangles sur 1,7 M. Textures à 256 px pour un monde (512 en intérieur), plafond de triangles de la porte par type de scène. Mesuré sur le village médiéval du LLM : 50 s, porte acceptée, 4 maisons visitables, 203 meubles posés sur 215, 0 chevauchement, 0 porte bloquée, 95 bâtiments dont aucun sur la voirie, 1,14 M de triangles, 57 Mo ; vue piétonne f3d depuis le départ (maison enduite, toit d'ardoise, porte sur rue, vraies fenêtres) ; test Node : depuis le départ, 9 m tout droit font entrer dans la maison par sa porte ouverte.

**Rendu à la demande (15/11/2026, règle de l'utilisateur : « le plus réaliste à la demande »).** Le médium demandé fixe la cible, à son meilleur : réaliste → photographie haut de gamme ; animé → animation haut de gamme (jamais un réalisme de la vie réelle qui retire le charme) ; un personnage de dessin animé « en version réaliste » → réaliste. (1) Moteur de scènes : `materiaux.styliser` transforme les 69 textures selon `style.cible` du contrat (photo → réaliste ; cgi_3d / figurine → « anime » : grain fin effacé, couleurs plus saturées et lumineuses, rugosité adoucie, relief des normales à 30 % ; cel_2d → « toon » : en plus, aplats de 6 couleurs) ; `exporter(..., rendu=)` et `composer(..., rendu=)`, rendu écrit dans les extras de la scène. (2) Pipeline objets et personnages : `universal_style_engine` reconnaissait le SUJET par une liste de franchises écrites en dur (« zig et sharko », « oggy », « lucky luke »…) et imposait son médium d'origine — « Zig et Sharko en version réaliste » sortait en « Cartoon 2D Xilam » ; `aligner_sur_cible` impose désormais le médium du contrat quand il contredit la famille déduite (audit : `impose_par_la_demande`). La liste de franchises reste comme a priori sans style demandé (à retirer au profit de la chaîne d'identité). (3) Formulations de médium des références (`reference_identite.RENDU_PAR_CIBLE`) écrites au niveau haut de gamme de chaque médium. (4) Meubler par priorité (`composer.meubler_par_priorite`) : une pièce pose d'abord ce que la demande nomme puis ses meubles typiques dans l'ordre d'importance ; un typique moins important qui bloque est retiré, un typique qui ne tient pas est écarté faute de place et dit comme tel (jamais un meuble demandé) — le cliquet de la porte (niveau 84) refusait sinon une maison pour deux chaises de cuisine. Limite : le style animé change les matières, pas encore les formes (pas de formes arrondies ni d'exagération de proportions propres à l'animation).

**Matière animée : gaz et liquides (15/11/2026, « un coup de parfum… tout doit être compris »).** `monde/emetteurs.py` : six lois physiques paramétrées (brume de vaporisateur, fumée, vapeur, flamme, jet de liquide, gouttes) — cône d'émission, traînée de l'air (τ), poussée d'Archimède ou gravité, vent, croissance par diffusion ou rétrécissement, bouffée ou flux continu, boucle ; ordres de grandeur réels (un vaporisateur porte ~0,4 m puis s'étale ; un jet monte à v²/2g ; similitude de Froude : un jet deux fois plus grand monte deux fois plus haut). Particules translucides ou lumineuses (matériaux `brume`, `fumee`, `vapeur`, `flamme`) animées en translation et échelle ; `monde/animation_gltf.py` écrit ces pistes dans le GLB après l'export (trimesh n'écrit aucune animation). Le contrat de demande lit, par sujet, la matière émise (`emission` : type, point haut/avant/bas, mots exacts) ; le pipeline pose l'émission, à l'échelle de sa source, sur le modèle livré (`monde/emissions_objet.py`, `livraison.emission_couleurs`, choisi par l'interface). Les fontaines des villes et des mondes jaillissent (`composer.jets_des_fontaines`). Vérifié en rendus f3d à plusieurs instants (brume sortant du bec puis nuage ; jet de fontaine sur une place pavée). Limite de cette première version : particules sphériques, aspect « bulles » — levée le 16/11 ci-dessous.

**Vraie matière : gaz simulés, veines d'eau, bouche lue sur la référence (16/11/2026, « pas un effet bulle mais un vrai effet, comme les rivières et fontaines qui coulent ; même lourd, la qualité se paye »).** (1) **Gaz** — `monde/gaz.py` : solveur eulérien de fluide incompressible (grille MAC, advection semi-lagrangienne RK2, MacCormack limitée pour la densité, confinement de vorticité, projection EXACTE par transformées en sinus : bords ouverts, le gaz sort librement ; couche éponge au bord ; vent = écoulement ambiant). Chaque milieu (`MILIEUX` : brume, fumée, vapeur, flamme) porte ses ordres de grandeur (évaporation, refroidissement, poussée, opacité, diffusion de Mie vers l'avant, émission de corps noir). Le gaz est simulé à sa TAILLE RÉELLE puis posé à l'échelle du modèle ; une bouche plus petite que la grille garde le flux de quantité de mouvement et le débit de la vraie bouche (le jet lointain ne dépend que d'eux) ; un freinage par mélange turbulent sous la grille empêche l'anneau de tourbillon, trop régulier, de filer deux fois trop loin (vaporisateur : 0,68 m simulés avant, 0,28 m après — 20 à 30 cm observés) ; une pré-simulation grossière (40 cellules) mesure où va le gaz et la simulation finale (128 cellules sur le plus grand côté, `AURORA_GAZ_RESOLUTION`) ne couvre que cette région ; bouffée éteinte avant de recommencer, flux continu bouclé par fondu enchaîné (raccord mesuré = changement entre deux images voisines). `monde/volume_gltf.py` écrit le volume dans le GLB : nœud vide + extras `aurora_volume` (schéma `aurora.volume.v1` : boîte, cadence, optique, direction) + images uint8 en racine de la densité compressées zlib dans une vue du tampon ; `lire()` le relit (preuve dans le fichier). Le viewer (`src/services/matterVolume.ts`, monté par `components/MatterAnimator.tsx`, sources enregistrées au chargement du GLB dans `ModelView`) le rend par lancer de rayons : diffusion simple avec ombre propre, phase de Henyey-Greenstein, ciel, corps noir pour la flamme, fondu entre deux images, détail fractal animé sous la grille ; le cadrage inclut la boîte du gaz. Vérification indépendante : chaque volume est écrit en VTK (`journal/verifications/*.vti`) et rendu par `f3d --volume` à 0,15 / 0,45 / 1,2 s (`apercus/emission_*_volume_*.png`), plus le GLB livré de face. (2) **Bouche et direction** — `monde/reperage_emission.py` : le peintre de la référence dessine l'émission demandée ; l'objet est détouré (BiRefNet), le fond est un polynôme lisse ajusté par moindres carrés robustes, la matière émise est l'écart au fond hors de l'objet ; sa direction est l'axe du tronçon proche ; la bouche est POINTÉE par la vision locale (`qwen3-vl:8b-instruct`, coordonnées 0-1000, `AURORA_VLM_POINTEUR`), car un jet passe souvent devant une autre partie de l'objet (l'oreille du lapin) ; sans vision, sommet du cône prolongé (largeur linéaire depuis la bouche) ; report sur le modèle par la vue de face et les sommets sous le point. Flacon lapin : la brume partait du front du lapin (« devant à 88 % ») ; elle part désormais du bec de la pompe, vers la droite et en montant, comme la référence. (3) **Liquides** — `emetteurs.veine` : un jet est une VEINE continue (axe balistique, rayon par conservation du débit r₀√(v₀/v), ondulation de Plateau-Rayleigh λ ≈ 9 r₀ croissante), brisée en couronne de gouttes là où elle ralentit (25 % de v₀) — la couronne retombe DANS la vasque — avec éclaboussures au point de réception ; UV le long de l'écoulement et matériau `eau_vive` dont l'écoulement est déclaré (`aurora_flow` : `defilement: continu`, `vitesse_uv` physique, `masque: aucun`, écrit dans les extras du matériau par `export_gltf`). Le shader d'écoulement de `ModelView` fait défiler couleur ET relief à la vitesse du jet ; il n'enveloppe plus qu'une fois un matériau partagé (l'eau vive de 8 fontaines et leurs ~1 900 gouttes redéclarait sinon les uniformes et l'eau ne compilait plus). (4) **Objets qui émettent** — un constructeur déclare ses bouches (`_Atelier.bouches` → `Objet.meta["bouches"]`, ajustées comme les pièces) : la fontaine jaillit par sa buse et sa vasque reçoit l'eau ; `composer.emissions_des_objets` fait émettre tout objet d'une scène (villes, mondes). Essais réels : flacon lapin (`application/output/3d/conversations/flacon_lapin_parfum/lapin_parfum_20261116_0114/modele/emission_couleurs.glb`, brume 56×24×25 cellules de 4,9 mm, 90 images, 0,4 Mo), étape rejouable `python -m monde.emissions_objet --run <run> --type brume` ; place avec fontaine par le compositeur natif (`application/output/3d/conversations/place_fontaine/place_fontaine_20261116_0211/`, 8 jets, porte acceptée au cliquet 88, gros plan f3d `apercus/fontaine_jet_gros_plan.png`). Tests : `tests_agi/test_monde_gaz.py`. Limites : le gaz ne contourne pas encore l'objet (pas d'obstacle voxelisé) ; f3d montre le volume à part du GLB (un GLB ne porte pas de volume standard) ; solveur sur processeur (~2 min 30 pour une bouffée à 128 cellules) ; les rivières gardent l'ancien défilement sans direction d'écoulement ; pas encore de vent dans les arbres, de versement ni d'éclaboussure de récipient.

**Limites mesurées.** Logements d'un seul niveau à pièces rectangulaires (ni étage, ni mezzanine, ni pièce en L ; une cuisine ouverte n'est qu'une adjacence) ; le plan peut ajouter un couloir alors que le programme en demande déjà un ; petites cuisines et chambres perdent parfois un meuble (rapporté) ; chaises posées au bord de la table, pas dessous ; un meuble haut peut se retrouver contre un bout de cloison au milieu de la pièce ; villes à plat, non posées sur un relief ; toits en pente seulement sur volumes rectangulaires ; voiture et mobilier stylisés ; aucune animation de scène branchée (chaque objet reste un nœud animable, les vantaux de portes pivotent sur leurs gonds) ; une vraie ville nommée (données OpenStreetMap, `osmnx`) et la bibliothèque d'objets d'Infinigen demanderaient une installation, non faite.

### 1.45 Planche d'identité intégrale, compréhension anatomique 2D→3D multi-vues, milieux physiques continus, stratégie multi-moteurs, rigging & animation multi-physique glTF 2.0, MCP Studio, pont DCC autonome et routage cognitif — 19 novembre 2026

**1. Planche d'identité, compréhension anatomique 2D→3D multi-vues, sujets connus & inconnus haute gamme & modifications d'apparence fidèles (`lecture_demande.py`, `identite_visuelle.py`, `reference_identite.py`, `anatomie_vues_3d.py`, `cartoon_2d_volumizer.py`, `juge_identite.py`, `livraison_organisee.py`, `aurora_3d_pipeline.py`, `aurora_hunyuan/aurora_trellis_wrapper.py`).**
- Contrat `aurora.lecture-demande.v2` enrichi sans rupture de schéma : `cadrage` (`"entier"` | `"buste"` | `"tete"` | `null`) + `cadrage_justification`, et par sujet `modifications` (`{texte, texte_en, remplace_tenue}` ou `null`) distinguant un delta d'apparence demandé par l'utilisateur (ex. « Bowser en smoking blanc ») d'un vêtement inventé, plus bascule mémoire automatique sur `qwen3-vl:8b-instruct`.
- `identite_visuelle.py` : requêtes enrichies (`full body png`), détecteur de troncature `evaluer_completude_decoupe`, écartement CLIP des logos, désambiguïsation en 2 passes (dominance de provenance + marge DINOv2 sur graines exclusives), priorité `corps_entier=True` et typographie TrueType UTF-8 nette dans `ecrire_planche` (`planche_identite.png`).
- `anatomie_vues_3d.py`, `aurora_trellis_wrapper.py` & `cartoon_2d_volumizer.py` : décomposition cognitive VLM (`qwen3-vl:30b` déchargé via `keep_alive=0`, schéma neutre sans exemples contaminants, **Règle Projective Multi-Ancres Sagittales** distinguant un appendice dorsal médian unique vu sous deux angles 3/4 opposés de deux ailettes latérales, drapeaux morphologiques `tete_col_type`, `corpulence_type`, `a_des_oreilles_visibles`, `a_truffe_proeminente_coloree`, `a_des_doigts_visibles`), canonisation studio A-pose `~22°` (`synthetiser_face_3d_canonique`), détourage `birefnet-general` à seuil adaptatif préservant les doigts/orteils blancs et le contre-ombrage gris clair avec redimensionnement `LANCZOS` en alpha prémultiplié (`_resize_rgba_premult`), reconstruction `TRELLIS.2-4B` mono-vue Hero (`AURORA_TRELLIS2_MONOVIEW_HERO=1`, `TEX_CFG=3.5`, `remesh_project=0.72` anti-rubans internes), hygiène topologique soudée par `POSITION` 3D (`hygiene_topologique_glb_mesh`, zéro trou sur les îlots UV d'extrémités) et préservation du contre-ombrage dans `cartoon_2d_volumizer.py` — validé sur personnages 2D connus comme sur créations originales inconnues complexes (`465 965` faces PBR 4K). `livraison_organisee.py` isole tous les brouillons intermédiaires dans `travail/`.

**2. Milieux physiques continus haute gamme — Liquide, Gaz/Brume, Végétation/Rochers/Paysage, Fontaine sculptée & Architecture HD (`monde/liquides_contenus.py`, `monde/emetteurs.py`, `monde/paysage.py`, `monde/arbres.py`, `monde/volume_gltf.py`, `monde/meubles.py`, `monde/ville.py`, `monde/plan.py`).**
- `liquides_contenus.py` & `emetteurs.py` : récipients en verre cristallin réfractif (`KHR_materials_transmission=0.94, ior=1.5`, zéro disque opaque), liquide réfractif (`KHR_materials_volume`, ménisque capillaire concave `y_bord > y_centre`, galets immergés), et cuisson statique au repos `t_freeze` des poses et échelles millimétriques des gouttes (`<= 17,5 mm` avant lancement de l'animation — zéro sphère métrique au repos).
- `paysage.py`, `arbres.py` & `meubles.py` : reliefs multi-biomes (falaises fracturées granite/ardoise, crêtes neigeuses, prairies ripariennes, blocs et galets de Voronoï, `max_NORMAL_diff = 0.0`, `dry_pct = 0.00 %`), conifères alpins étoffés jusqu'au sol, feuillus multi-lobes organiques (`alphaMode = MASK`) et arbustes enracinés (`0` plante flottante `> 5 mm`), et fontaines classiques sculptées en travertin (socle pavé à 2 degrés, fût cannelé 20 gorges, vasques godronnées double coque, pommeau sommital, 4 becs tournés creux en laiton et anneaux d'écume).
- `volume_gltf.py` : représentation glTF 2.0 multi-coques ellipsoïdales convexes imbriquées (`8` coques `subdiv=2`, `doubleSided=False`, `specularFactor=0.0`, normale découplée `N=(0,1,0)`, modulation fBm + dithering Bayer 4×4) calibrée sur l'épaisseur optique verticale Beer-Lambert avec `0.00 %` de sommets sous le terrain (`below_terrain = 0.00 %`) et zéro artefact géométrique rasant sous `f3d` et Three.js.
- `ville.py` & `plan.py` : bâtiments urbains 3D haute définition à embrasures de fenêtres et portes réellement creusées (`13,6–36,0 cm`), linteaux/clés de voûte/appuis de pierre, meneaux 3D, balcons en fer forgé sur consoles, marquise d'entrée vitrée, chaînes d'angle à bossages, toiture mansardée à lucarnes vitrées 2 pentes, gouttières/descentes EP et cheminées (`0` triangle UV dégénéré).

**3. Planificateur Stratégique 3D Multi-Moteurs & Assemblage Spatial Sans Collision (`three_d_strategy_planner.py`).**
- Décomposition déterministe (`< 5 ms`) des scènes simples ou composites en graphe d'entités typées (`EntitySpec`), routage par entité vers le moteur optimal (`neural_trellis2`, `neural_hunyuan3d`, `cad_manifold64`, `procedural_parametric`, `blender_procedural`, `world_monde`) avec ordonnancement mémoire `Batch-by-Engine`, placement spatial sans collision (`solve_scene_layout` avec raycast vertical et barrière d'espacement), et assemblage glTF 2.0 multi-nœuds non destructif (`compose_multi_entity_gltf_scene` conservant peaux, morph targets, matériaux PBR et animations unifiées).

**4. Rigging universel glTF 2.0 (`Animation = ON` sans mouvement) & Moteur d'Animation Fluide Multi-Physique (`universal_gltf_rigger.py`, `aurora_gltf_animator.py`, `semantic_animation.py`, `mesh_acceptance_gate.py`).**
- `universal_gltf_rigger.py` : rigging glTF 2.0 conforme sur les 4 familles morphologiques (`biped_humanoid`/`quadruped_creature` via Blender/Rigify ou géométrique, `botanical_branching`, `articulated_multiparts`, `axial_deformable`), `100 %` des sommets pondérés à somme `1.0`, `0` animation inventée, multi-personnages à squelettes indépendants (`rig_multi_character_glbs`), et message français explicite confirmant que le modèle est bien riggé.
- `aurora_gltf_animator.py` : 5 solveurs haute performance combinables simultanément dans un même clip `animations[0]` :
  1. `SkeletalFluidSolver` : interpolation Hermite `CUBICSPLINE` (continuité d'hémisphère quaternionique), IK d'appui plantaire sans patinage, ancrage exact au relief des maillages skinnés déformés (`_pin_skinned_ground_tracks` via `IBM + JOINTS_0/WEIGHTS_0`, garde au sol `+1,6 à +2,3 mm` sur tout le cycle sans enfoncement ni lévitation) et dynamique secondaire RK4 ressort-amortisseur sur chaînes ouvertes (`Tail_*`, `Branch_*`, `Wing_*`).
  2. `MorphDeformationSolver` (`<= 4` morph targets/primitive compatibles `f3d 2.5.0` & Three.js, poids bornés `[0, 1]`) : vagues océaniques 3D de Gerstner, tissu/drapeau au vent, corps mou incompressible (`det F ≈ 1`) et respiration.
  3. `CurlParticleFluidSolver` : essaims multi-nœuds instanciés (nuageons multi-coques convexes sans couture et gouttes réfractives subdivisées) pour vortex/brume 3D sans divergence (`∇·v = 0`) combinables avec l'animation squelettique d'un arbre au vent et fontaines balistiques recyclées.
  4. `CoupledMechanicsSolver` : roulement sans glissement (`|Δθ·R - Δs| < 1e-5`, roues parentées ou sœurs synchronisées), trains d'engrenages au rayon primitif exact (`-z_i/z_j`), rotors de drone anti-stroboscopiques + portance, et charnières exactes.
  5. `MultiEntityChoreographer` : chorégraphies multi-acteurs (`synchronized_walk`, `face_to_face`, `pursuit_chase`, `orbit`) avec synthèse squelettique interne automatique et barrière temporelle anti-collision.

**5. Serveur MCP `aurora-3d-studio` & Pont Universel DCC Autonome (`aurora_3d_mcp_server.py`, `.mcp.json`, `routes/mcp_bp_routes.py`, `dcc_bridge_manager.py`, `DccBridgePanel.tsx`).**
- Serveur MCP JSON-RPC 2.0 actif en **stdio** (`probe_mcp_tools` / `invoke_mcp_tool`) et en **Streamable HTTP** (`POST /api/mcp`, `GET /api/mcp/servers`) exposant 9 outils (`plan_3d_strategy`, `generate_procedural_or_cad_3d`, `compose_multi_entity_scene`, `rig_glb_universal`, `animate_glb_multiphysics`, `render_f3d_multiview`, `inspect_3d_quality_full`, `dcc_discover_and_manage`, `dcc_execute_bridge`).
- Pont DCC multi-applications (Blender, Unity, Unreal Engine, Fusion 360, FreeCAD, OpenSCAD, Godot, Houdini, Maya, Cinema 4D, Krita + adaptateurs personnalisés) avec installation/désinstallation autonomes en espace utilisateur (`~/.local/share/auroraia/dcc_apps/`), protection des binaires système et journal d'audit chaîné SHA-256 (`.aurora/dcc_audit.jsonl`) assorti d'une notification française systématique.

**6. Sous-agents différenciés par modèle et niveau d'effort (`agi_core/cognitive_routing.py`, `agi_core/mission_protocol.py`, `agi_core/mission_tools.py`, `agi_core/mission_agent.py`, `application/agent_registry.py`).**
- Routage dynamique sur 4 phases cognitives (`research`, `reflection`, `test`, `correction`) et 4 paliers d'effort (`low`, `medium`, `high`, `max`) sélectionnant les modèles optimaux et budgets de raisonnement avec anti-auto-confirmation en phase `test`.

### 1.46 Fidélité photo Image & 3D, détourage multi-modèles, défloutage génératif sémantique, précision PBR au zoom 400 %, physique secondaire soudée sans fissure UV, arborescence propre & hygiène disque — 20 novembre 2026

Six améliorations de fond, 100 % généralistes à la source (zéro hardcoding de personnage ou de sujet), ont été intégrées et certifiées par 6 preuves réelles + audit visuel indépendant :

**1. Module Image — Verrouillage exact du ratio photo, séparation Fidélité vs Modification ciblée & Détourage PNG (`fluxWorkflow.ts`, `fluxKontextWorkflow.ts`, `imagePromptParser.ts`, `imagePromptBuilder.ts`, `cognitivePromptDirector.ts`, `useImageViewLogic.ts`, `AuroraV4ImageView.tsx`, `image_cli.mjs`, `routes/asset_bp_routes.py`).**
- Suppression des redimensionnements déformants (`ImageScale` `crop: disabled/center`) au profit de `ImageScaleToTotalPixels` (`lanczos`) et `computeAspectPreservingFluxDims` (`auto_ref` / `Ratio Photo`) : une photo portrait (`462×664`) sort en portrait exact (`848×1216`, écart de ratio `< 0,3 %`, zéro rognage).
- Séparation explicite des intentions `replicate` (`FAITHFUL REPRODUCTION LOCK`, sans décor inventé ni injection Wikipédia sur des expressions déictiques), `edit` (`UNCHANGED IDENTITY & ATTRIBUTES LOCK` + `EXPLICIT DELTA`) et `restyle` (`realisme` vs `animatique`).
- Détourage transparent RGBA automatique sur demande (`wantsCutout`) ou via le bouton UI « Détourer PNG » connecté à `POST /api/image/cutout` (`photo_rectifier.detourer_sujet_intelligent`).

**2. Module 3D — Compréhension sémantique photo, défloutage multi-spectral + génératif ancré, détourage multi-modèles & garde CIE Lab anti-saignement (`photo_rectifier.py`, `anatomie_vues_3d.py`, `aurora_3d_pipeline.py`, `flux_reference_synth.py`, `perfection_gate.py`).**
- `analyser_semantique_photo_3d` (VLM + fallback CV2) identifie avant toute reconstruction `nature_sujet`, `medium_origine`, `cible_rendu` (`realisme` vs `animatique`), `mode_intention`, `profil_facial_type` (`visage_plat` | `museau_court` | `museau_allonge`, supprimant tout biais museau de chien) et `attributs_verrouilles_en`.
- `detourer_sujet_intelligent` choisit automatiquement `birefnet-portrait.onnx` pour les personnes réelles sur fond chargé, ou le consensus `birefnet-general.onnx` + `isnet-general-use.onnx` + barrière de gradient pour protéger les pelages/vêtements blancs et conserver les accessoires ajoutés à proximité (`<= 6 %` diag).
- `diagnostiquer_flou_et_degradation` + `restaurer_nettete_photo` : déblocage bilatéral JPEG, déconvolution Richardson-Lucy en CIE Lab, super-résolution `RealESRGAN_x4plus.pth`, et — **uniquement si un flou sévère persiste** (`edge_width >= 3,6 px`, jamais sur un portrait réel déjà net) — défloutage génératif sémantique `VAEEncode` img2img guidé par la compréhension VLM et verrouillé par `IoU >= 0,85` + conservation chromatique.
- `_proteger_achromatique_contre_saignement_lab` empêche tout saignement chromatique d'un accessoire vif (ex. bracelet turquoise) sur une surface blanche/achromatique adjacente lors de la volumisation 2D→3D.
- Correction de la convention d'azimut Blender Z-up (`az 270° = face +Z`, `000° = droite`, `090° = dos`, `180° = gauche`) dans `perfection_gate.py` et `livraison_organisee.py`, et saut automatique de la synthèse 4-vues inutilisée quand `AURORA_TRELLIS2_MONOVIEW_HERO=1`.

**3. Précision PBR au zoom 400 % & `normalTexture` systématique 0 Mo VRAM (`pbr_highres_refiner.py`, `pbr_cartography.py`, `aurora_trellis_wrapper.py`, `aurora_3d_pipeline.py`).**
- Suppression de tous les verrous par mots-clés legacy (`samourai`, `chitine`, `hibou`) et du court-circuit `"fidele"`.
- **Cas A universel** (`_apply_surgical_face_case_a`) : détection faciale YuNet (`R=1024`) + recalage par similitude + égalisation CIE Lab + fondu `C2` sur tout portrait/personnage détecté.
- **Cas B universel** + **`sharpen_atlas_360_uv_safe`** : projection haute netteté frontale par Z-buffer (`dot(N,+Z) >= 0,48`) protégée par cohérence de luminance (`L_corr >= 0,38`), micro-netteté 360° Lab sur `L*` uniquement (`gain = 0` sur les `2 px` de bordure UV), et synthèse systématique d'une vraie `normalTexture` (`Scharr 3×3 + Sobel 5×5`, `normalScale` calibré par profil) câblée sur tous les runs mono-vue `TRELLIS.2` (`+58,9 %` à `+164,5 %` de gain Tenengrad mesuré au zoom 400 % sous `f3d`), plus déblocage de `AURORA_FACE_REFINE=1`.

**4. Physique secondaire d'animation haute fidélité & zéro fissure de couture UV (`universal_gltf_rigger.py`, `aurora_gltf_animator.py`).**
- Soudure topologique `_weld_mesh_topology` / `_weld_morph_topology` garantissant `max_seam_weight_diff == 0.0` et `max_seam_morph_crack == 0.0` même sur les maillages `TRELLIS.2` à `18 900+` îlots UV (`343 692` sommets).
- Chaînes secondaires `Hair_01/02`, `L/R_Ear_01/02`, `Scarf_01/02`, `Cape_01/02` (sans faux positif sur dos rond), `Cloth_Hem_B/L/R` pilotées par solveur inertiel RK4 à accélération parentale 2e dérivée, traînée aérodynamique, stabilisation VOR du regard et morph `cloth_garment_flutter` / `hair_run_stream` (`<= 4` targets `f3d`-safe, `max_internal_penetration == 0.0`).

**5. Arborescence de sortie propre & hygiène disque automatique (`livraison_organisee.py`, `hygiene_disque.py`, 10 services Python).**
- `mouvement/` strictement conditionnel (jamais créé vide sur un modèle statique), fusion unique `audits/` + `journal/` -> `journal/` (`rapport.json`), aperçus nommés `apercus/vue_{face,droite,dos,gauche}.png` sans doublon, purge automatique des brouillons (`travail/`/`work/`/`.ply`), `LISEZMOI.txt` dynamique, fermeture des fuites `tempfile(delete=False)` dans 10 services et exécution automatique de `hygiene_disque.nettoyer_temporaires_run` en fin de pipeline 3D.

### 1.47 Pile Vision Frontière (SAM 2.1 + BiRefNet_HR + NAFNet + GFPGANv1.4), déblocage natif `TRELLIS.2 1536_cascade` sur 16 Go VRAM & Dual Contouring `768³` — 20 novembre 2026

Suite aux essais terrain exigeants (photo multi-personnes avec jambes/holster d'un passant adjacent, portrait réel basse lumière avec flou de mouvement, et précision des mains/doigts), la pile native a franchi un nouveau palier (détail complet et feuille de route de passation dans [`PASSATION_CLAUDE_FRONTIERE_3D.md`](PASSATION_CLAUDE_FRONTIERE_3D.md)) :

1. **Isolation d'instance guidée + Matting cheveux 2048px (`frontier_vision_engine.py`, `photo_rectifier.py`)** :
   - Modèles installés dans `modele/frontier_vision/` (`sam2.1-hiera-large`, `BiRefNet_HR-matting`, `NAFNet-REDS-width64.pth`, `NAFNet-SIDD-width32.pth`, `GFPGANv1.4.pth`, `~2,08 Go` total).
   - Ancrage sémantique `Qwen3-VL` (`target_bbox`, `pos_points`, `exclude_bboxes`, `neg_points`, `framing_type`, `clipped_edges`, `has_partial_mask_or_occlusion`) → décodage `SAM 2.1 Large` avec soustraction explicite des boîtes d'exclusion (`m_excl`) → fusion `SAM2Matting` avec `BiRefNet_HR-matting` et décontamination couleur avant-plan Voronoï → `0 %` de fuite des jambes/passants adjacents tout en préservant les mèches blondes fines.
   - Proxy d'illumination basse lumière (`_make_lowlight_seg_proxy`) utilisé uniquement pour la prédiction de masque sur scènes `dark-on-dark`, plus **solidification volumétrique alpha 3D** dans `rectify_photo_for_3d` (évite l'effet gruyère dans les cheveux 3D sans altérer les cutouts PNG 2D).

2. **Défloutage de mouvement & Restauration faciale verrouillée en identité (`frontier_vision_engine.py`, `photo_rectifier.py`, `face_restore.py`)** :
   - Chaîne `NAFNet-SIDD-width32` (si bruit ISO) → `NAFNet-REDS-width64` (défloutage de mouvement pur par tuiles Hann C1 via `spandrel`) → `GFPGANv1.4` (domaine `[-1, 1]`, `fidelity_weight = 0.76` relevé à `0.86` si `ncc_lowfreq < 0.92`, chrominance peau CIE Lab verrouillée) → validée sur portrait réel flouté (`ncc_lowfreq = 0.9978`, `chroma_delta_lab = 0.91`), interdiction absolue de ré-écriture FLUX sur vrai visage humain.
   - Correction du `SIGSEGV` C++ OpenCV YuNet sur photos 2K/4K dans `face_restore.py` (`_YUNET_MAX_SIDE = 2048`).

3. **Déblocage `TRELLIS.2 1536_cascade` sur 16 Go VRAM & Dual Contouring `768³` (`aurora_trellis_wrapper.py`, `pbr_highres_refiner.py`, `pbr_cartography.py`, `aurora_3d_pipeline.py`)** :
   - Découpage ponctuel bit-exact par tranches de `262 144` lignes de `LayerNorm32`, `SparseConvNeXtBlock3d.mlp` et `SparseResBlockUp3d` dans les décodeurs VAE (`5,14 Go → ~120 Mo` ; `1,75 Go → ~60 Mo`), décharge CPU étape par étape dans `_decode_latent_lowmem` et libération complète de `_PIPE_CACHE` (`~16 Go` RAM CPU) avant `to_glb` → **`1536_cascade` (`642 767` faces) et `1024_cascade` (`6,96 Go` pic VRAM) passent nativement sur RTX 5070 Ti 16 Go**.
   - Wrapper `_call_to_glb_highres_dc` levant le plafond hardcodé `512³` de `o_voxel.postprocess.to_glb` vers **`768³` (`3,375×` plus de voxels DC, `remesh_project = 0.94`, `cone = 90°`, `decimation_target = 650 000`)** → géométrie étanche (`0` bord ouvert, zéro fissure UV noire) préservant doigts, yeux, masques et bijoux.
   - Verrou de haute courbure sur `_lisser_geometrie_post_remesh`, masquage optique adaptatif peau vs haute-fréquence (`compute_adaptive_skin_hf_normal_mask`), propagation `framing_type` / `is_real_human` (aucune jambe inventée sur un buste/portrait), correction du faux contournement de `porte_anti_masque` quand une personne porte un masque (`aurora_3d_pipeline.py`), et assouplissement intelligent de l'attente `vram_evict_before_paint` (`3600 Mo`).
   - **Preuve live `1536_cascade` + `DC 768³` sur Photo 1** (`634 551` faces, `5,47 Go` VRAM, `270 s`, `bords_ouverts 23 662 -> 370`, `ilots 103 094 -> 18 483`) : face avant sans aucune fissure UV et `0 %` de jambes/passants adjacents ; en revanche le mono-vue sur buste cadré coupé haut/bas a produit une coque creuse à l'arrière (rejet légitime par `perfection_gate`), identifiant le prochain chantier prioritaire documenté dans `PASSATION_CLAUDE_FRONTIERE_3D.md` (multi-vues 360° buste / `Hunyuan3D-2mv` + `UltraShape 1.0` `2048³` + `Trellis2TexturingPipeline` + `MoGe-2`).
   - Nettoyage disque validé (`+14 Go` libérés sur `application/output/*` en conservant l'arborescence, caches et anciens fichiers racine).

### 1.48 Audit du module 3D, génération 100 % locale et premier instrument du juge général — 20 novembre 2026

**Demande du propriétaire.** La meilleure qualité pour tout type de génération 3D (riggé ou non, simple ou complexe, sujet connu ou inconnu, scène ou élément seul, réaliste, cartoon ou tout autre style, fluide, gaz) et aucune faille. Douze décisions prises avant de commencer : génération 100 % locale ; quatre usages de livraison (viewer web, moteurs de jeu, impression 3D, rendu film) ; pour une photo, dos plausible avec la face gelée et entrée possible de plusieurs photos du même sujet ; rig couvrant corps, doigts, visage, squelette standard et physique secondaire ; juge général refondé ; banc d'essai fixe ; audit d'abord, puis corrections dans l'ordre de l'impact mesuré ; commits locaux à chaque étape ; téléchargements annoncés avant, doublons de poids supprimables après présentation de la liste.

**Audit (lecture seule, six rapports dans `audit/3d_2026-11-20/`).** `A_generation.json`, `B_rig_animation.json`, `C_juges.json`, `D_reference_vision.json`, `E_scenes_matiere.json` : 81 failles avec preuve fichier:ligne, dont 18 critiques et 45 majeures, et 124 infractions à la règle zéro hardcoding. `F_etat_de_l_art.json` : veille datée des modèles ouverts tenant sur 16 Go. `G_graphe_appels.json` : graphe d'imports statique — 498 des 736 fichiers de `application/python-services/` (205 709 lignes, 52 %) ne sont atteints depuis aucun point d'entrée, dont 326 scripts `proc_*` / `build_*` écrits pour un seul sujet. Un appel construit dynamiquement échappe à cette analyse.

Constats qui corrigent les sections précédentes de ce document :
- **La forme ne vient jamais que d'une seule image.** Dès que des vues supplémentaires existent, le wrapper passe `shape_image = face` (`aurora_trellis_wrapper.py`, drapeau `AURORA_TRELLIS2_SHAPE_MULTIVIEW=0`) : elles ne servent qu'à la texture. `Hunyuan3D-2mv` n'est chargé nulle part. La « multi-vue » amont de TRELLIS.2 est une concaténation de jetons, non entraînée.
- **Une coque est livrée après refus.** Sur la preuve `application/output/3d/preuves_frontiere/1_photo1_kitsune_1536/`, quatre essais notés 35/35/30/35 par la porte de perfection, puis le dernier maillage refusé est rangé dans `modele/modele_couleurs.glb`. La boucle de régénération ne change que la graine. La « porte anti-masque » relance deux fois puis livre. La vue de face qualifiée de « très propre » au § 1.47 présente des trous et dix fragments flottants.
- **Les portes qui bloquent ne mesurent pas la géométrie.** Le verdict vient d'un modèle de vision sur une planche à environ 384 px par vue ; ses trois votes reçoivent la même entrée à température nulle. Le scoreur à cinq axes note la même coque 88/100 (`manifold_health` ne prend que 40 ou 100, plancher 30).
- **Le cliquet du § 1.25 est un compteur.** `representative_judge_oracle.py` (41 703 lignes, une fonction de 30 826 lignes) n'est importé par aucun fichier du parcours de génération ; ses seuils sont saturés depuis le niveau 310 (état : 884) et plusieurs plafonds sont la mesure d'un objet d'essai. Sa refonte est décidée ; le fichier sera archivé.
- **Rig et animation.** Tout être vivant est traité en humanoïde (`subject_kind='humanoid'` dans les routes) ; aucun visage n'est riggé ; les poids du riggeur géométrique viennent d'une distance euclidienne ; la porte du rig ne pose jamais le squelette ; la racine est bornée à 0,22 par une tangente hyperbolique (personnages qui courent sur place) ; `anim_metrics.py` et UniRig n'ont aucun appelant.
- **Amont.** Des dictionnaires de personnages tournent en production (502 noms dans `agi_core/prompt_intelligence.py`) avec des faux positifs mesurés (« un pain au levain » classé personnage d'animé) ; un sujet nommé inconnu abandonne le run ; low-poly, voxel, cel-shading et sculpture n'ont aucun chemin géométrique.
- **Scènes.** Aucun pont entre un objet reconstruit et le moteur `monde/` ; ce que le moteur ne sait pas représenter (étage, catégorie hors vocabulaire) est omis en silence ; le gaz simulé n'existe hors du viewer Aurora que comme imitation.
- **Parité.** L'interface, le CLI et la route du tunnel ne produisent pas le même modèle (résolution, nombre d'essais, MV-Adapter coupé par `--max-precision`).
- **Tests.** Sur les sept fichiers de régression de la passation : 56 réussis, 2 en échec ; les deux échecs comparent le texte source à une ligne attendue (`AURORA_TRELLIS2_REMESH`), périmée depuis le retour au remaillage.

**Génération 100 % locale (commit `5d5b6cc`).** Le pipeline confiait la reconstruction au service Meshy (affiché « Atlas ») dès qu'une clé avait des crédits, `AURORA_MESHY` valant 1 par défaut ; le journal de la preuve ci-dessus montre l'appel et le refus `402 Payment Required`. `AURORA_MESHY` vaut désormais 0 par défaut ; `meshy_client.voie_autorisee` garde `_appel`, seule fonction par laquelle passe chaque requête. `AURORA_MESHY=1` rouvre la voie sur demande explicite. Vérifié : `tests_agi/test_generation_100_locale.py` (4 tests, aucun réseau) et `tests_agi/test_3d_neural_readiness.py`. Conséquence non résolue : `scene_orchestrator._poser_le_personnage` ne riggait et n'animait un personnage de scène que par ce service ; en local il reste figé. Les recherches d'images d'identité (Wikipédia, moteurs de recherche) envoient toujours les mots de la demande.

**Premier instrument du juge général (commit `2bca46d`, `application/python-services/juge_3d/`).** `juge_3d.maillage` lit le fichier tel qu'un viewer l'affiche (transformations de nœuds appliquées, aucune texture décodée) et soude les sommets de même position. `juge_3d.solidite` mesure, sans aucune règle propre à un sujet et sans GPU : ouverture (longueur des bords libres sur la racine de l'aire), morceaux et fragments flottants (écart mesuré entre surfaces), intérieur visible depuis 26 directions, épaisseur traversante sur largeur de silhouette, et corrélation entre le relief de la face et la position du dos une fois l'inclinaison retirée. Trois formes en sortent, comme description et non comme verdict : `volume`, `plaque`, `coque`. Les rayons sont parallèles, un par pixel, et chaque face est tramée exactement. Vérifié : `tests_agi/test_juge_3d_solidite.py` (12 tests sur des solides de géométrie connue, invariance au découpage et à l'indexation) ; sur la preuve réelle, 5,9 s et 0,4 Go : `coque`, épaisseur 0,36 % de la largeur, relief 106 fois l'épaisseur, corrélation face/dos 0,97, dix fragments flottants. Usage : `python -m juge_3d.solidite FICHIER`.

**Banc d'essai (`application/python-services/banc_3d/corpus.json`, schéma `aurora.banc-3d.v1`).** Dix-sept créneaux qui décrivent des familles de demandes (entrée, style, livrable, usages, exigences mesurées) et jamais un sujet ; chaque créneau porte plusieurs sujets interchangeables, les suivants servant à vérifier une correction sur un sujet qu'elle n'a jamais vu. Aucun module du pipeline ne lit ce fichier. Les deux photos d'essai du propriétaire sont rangées sous `Inputs/banc_3d/` (ignoré par git).

**Première correction mesurée : un volume fermé là où une seule vue rendait une coque (commit `7a07835`).** Cause établie par l'audit (A-01, A-02, A-03) : une image seule ne porte aucune information sur l'arrière du sujet ; devant un cadrage coupé, le générateur mono-vue rend selon les tirages un volume ou une photo extrudée, et la « porte anti-masque » répondait à la seconde par une exemption lue dans les mots de la demande, le même calcul sous une autre graine, puis la livraison de la coque.
- `juge_3d/attente.py` : forme attendue (`volume`, `coque`, `plaque`, `inconnue`) tirée de la nature du sujet (un être vivant est un volume) ou d'une question de géométrie posée au modèle de vision sur la référence, sans liste de sujets ; une réponse absente vaut `inconnue`.
- `juge_3d/pose_reference.py` : retrouve par silhouette d'où la référence regarde un maillage (192 caméras, deux verticales possibles) et rend la rotation vers la convention glTF, avec l'écart au meilleur candidat éloigné ; aucune convention d'axes de moteur n'est supposée.
- `volume_multivues.py` (`python volume_multivues.py --face REF --sortie GLB [--vue gauche=…] [--vue dos=…] [--vue droite=…] [--cadrage …] [--photo-reelle]`) : face de la référence inchangée ; vues gauche, dos et droite prises parmi les photos de l'utilisateur ou dérivées par MV-Adapter au cadrage réel puis détourées ; forme par `Hunyuan3D-2mv`, moteur entraîné sur des vues étiquetées, présent sur le disque et jamais appelé auparavant ; fragments flottants retirés et maillage allégé ; modèle remis d'aplomb par recalage de silhouette ; matière par le peintre de TRELLIS.2 (`Trellis2TexturingPipeline`, lui aussi jamais appelé auparavant) ; mesure finale, succès seulement pour un `volume`. Rapport écrit à côté du modèle (`*_volume_multivues.json`).
- `volume_multivues.assurer_le_volume` porte la décision en un seul endroit, et `aurora_3d_pipeline.py` l'appelle après chaque reconstruction mono-vue (variable `AURORA_VOLUME_MESURE`, 1 par défaut) : un volume est gardé ; une forme mince attendue (coque, plaque) est gardée ; une forme mince que rien n'explique est reconstruite, le fichier mince restant à côté sous `<nom>_monovue_<forme>.glb` ; une reconstruction qui échoue rend un échec avec son motif et ne remplace rien. Les photos de profil et de dos fournies par l'utilisateur sont transmises comme vues.
- **La voie mono-vue est instable sur cette entrée, ce qui justifie de mesurer plutôt que de supposer.** Même photo, même référence (alpha différent sur 0,14 % des pixels) : le livrable de la session précédente est une coque, et la passe mono-vue rejouée ce soir par le pipeline (`application/output/3d/banc/20261120/photo_buste_voisins_t0/`) a rendu un volume (épaisseur minimale 32 % de la largeur, corrélation −0,16, dos présent), que la mesure a gardé sans reconstruction. La porte de perfection a refusé ce volume avec le même score et les mêmes mots que les quatre coques (35, « morceaux manquants/fondus ; sujet éclaté ; ne correspond pas à la demande ») : elle ne distingue pas les deux cas, et le maillage refusé reste rangé dans `modele/modele_couleurs.glb` (constats C-01 et A-03, non corrigés).
- `mvadapter_multiview.py` (commit `380dc48`) : chemins rendus absolus (appelé avec un dossier relatif, le générateur calculait ses vues puis ne pouvait pas les écrire), et cadrage de l'ancre devenu un paramètre (« full body » était écrit devant un buste).
- Décision prouvée sur le livrable réel de la session précédente (`python volume_multivues.py --assurer MAILLAGE --face REF --etre-vivant`, `application/output/3d/essais/volume_buste/20261120_decision/`) : coque mesurée, reconstruction déclenchée sans intervention, volume écrit à la place du fichier en 322 s, coque conservée sous `buste_mesh_monovue_coque.glb` ; relues après coup, les deux mesures donnent `volume` et `coque`. Cette branche n'a pas encore été observée à l'intérieur d'un run complet du pipeline, la passe mono-vue de ce soir ayant rendu un volume.
- Mesuré sur la photo de buste du propriétaire, même référence, module exécuté de bout en bout (`application/output/3d/essais/volume_buste/20261120_natif/`, planche f3d `avant_apres_buste.png`) : avant — `coque`, épaisseur 0,36 % de la largeur, corrélation face/dos +0,97, 403 arêtes libres, 10 fragments flottants ; après — `volume`, 43 %, −0,41, 0 arête libre, 0 fragment flottant, 650 000 faces, texture 4096, 355 s (vues 99 s, forme 123 s à 6,4 Go de VRAM, matière 112 s à 7,0 Go). Tests : `tests_agi/test_volume_multivues.py`, `test_juge_3d_attente.py`, `test_juge_3d_pose_reference.py`, `test_mvadapter_vues.py`.
- Limites : le dos est inventé tant qu'aucune photo de dos n'est fournie ; le haut coupé par le cadre de la photo reste plat (le cadrage n'est pas complété) ; la géométrie est plus lisse que celle du mono-vue en 1536 ; la face n'est pas reprojetée depuis les pixels de la photo ; l'étiquetage gauche/droite des photos de l'utilisateur vient encore d'un classifieur ; la branche à plusieurs personnages garde son ancienne relance par graine ; la correspondance entre les vues dérivées et les étiquettes du moteur de forme a été établie sur les exemples du moteur et sur cet essai, pas encore par un objet de géométrie connue.

**Autres corrections du même jour.** `universal_gltf_rigger.cote_d_un_os` (commit `9bd91ff`) lit le côté d'un os sur un mot entier : la garde anatomique de `verify_gltf_rig` ne reconnaissait pas `L_UpperArm` et lisait `R_FrontLeg_Lower` à gauche, donc ne s'exécutait sur aucun squelette du riggeur. Active, elle refuse la sortie du riggeur géométrique sur deux tests existants (le bassin capte 30 % des sommets des bras, constat B-03) ; ces tests sont marqués défaut connu, strictement. `ModelView.tsx` (commit `c9dc582`) lit `path` dans le résultat du riggeur : le repli « rig seul » lisait `output_glb`, que le riggeur n'écrit pas, et jetait un rig réussi (vérifié par `tsc --noEmit`, non exercé dans l'interface). `poids_doublons.py` (commit `2f26e71`) recense les fichiers de poids identiques et, sur demande explicite seulement, les réunit par lien physique sans retirer aucun chemin ; mesuré sans exécuter : 18 groupes, 56 Go. `profil_qualite_3d.py` porte désormais seul le profil « précision maximale » : la ligne de commande posait 1536_cascade, 20 pas et une projection de 0,94 quand la route `/api/3d/run-pipeline` posait 1024_cascade, 16 pas et 0,5, si bien que la même demande donnait par le tunnel un modèle plus pauvre (constat A-06) ; le pipeline et la route appliquent ce profil et la route transmet `--max-precision` (`tests_agi/test_profil_qualite_3d.py`). Restent différents entre les parcours : le nombre d'essais après refus (2 par la route, 4 en ligne de commande) et deux réglages que seule la route pose (`AURORA_TAUBIN_ITERS`, `AURORA_VLM_CRITIC`).

**Non établi et limites.** L'audit lui-même vient de la lecture du code, des journaux et de l'unique livrable resté sur disque (les dossiers de preuve cités aux § 1.41 à 1.44 ont été vidés le 20 novembre). Le juge général ne mesure encore que la solidité et la pose ; texture, rig, mouvement, scène, impression et export moteur restent à écrire, ainsi que le verdict complet et le cliquet lié à des mesures. Le lanceur du banc n'existe pas encore et aucun créneau n'a été rejoué. Sur les 81 failles, seules celles nommées ci-dessus sont traitées ; la porte de perfection reste le juge par modèle de vision décrit plus haut. Les candidats de la veille (UltraShape, SkinTokens, MHR, PartCrafter, Qwen-Image-Edit multi-angles) n'ont pas été mesurés sur ce poste ; Pixal3D est fermé aux utilisateurs de l'Union européenne par son dépôt.

<a id="ensemble"></a>
### 1.49 Juge mesuré branché sur chaque génération, banc de référence et pannes corrigées à la source — 21 novembre 2026

**Persistance du cliquet mesuré.** L'ajout de preuves et le resserrement verrouillent toute la transaction de lecture et de modification entre processus. Chaque écriture publie une révision empreintée dans la copie de reprise avant de remplacer le fichier principal. Une interruption entre les deux écritures ou une corruption d'une seule copie conserve les seuils prouvés. Si toutes les copies présentes sont invalides, le juge signale l'erreur et ne réinitialise aucun seuil. Les états valides antérieurs sans révision restent lisibles. Une livraison multi-fichiers acceptée fournit une seule mesure par seuil, la moins favorable des mesures retenues. Les tests exercent la concurrence, l'interruption, la corruption et le comptage, sans produire de nouveau GLB.

**Resserrement sur livraisons distinctes (29 novembre 2026).** Le juge de livraison calcule le SHA-256 des fichiers mesurés et identifie la livraison par l’ensemble de leurs empreintes. Il conserve la mesure la moins favorable de la livraison par seuil. Une copie renommée peut être jugée de nouveau mais n’ajoute aucune preuve pour le même seuil. La première preuve identifiée ouvre une nouvelle série pour le seuil et conserve sa valeur effective, son historique et son niveau antérieurs. Après au moins huit livraisons distinctes, le resserrement demande une nouvelle mesure pour chaque seuil qui bouge. Il avance de la moitié de l’écart vers la mesure la moins favorable de la fenêtre courante, de sorte que toutes les mesures de cette fenêtre passent encore. Les seuils de définition restent exclus du resserrement.

Ce contrat concerne le juge partagé appelé en fin de pipeline natif, y compris depuis le web ou le CLI lorsqu’ils utilisent ce pipeline. Il ajoute une lecture séquentielle des fichiers, avec un tampon de 1 Mio, et conserve les empreintes déjà comptées même après la sortie des mesures de la fenêtre de 200 observations. Le registre d’empreintes croît avec les livraisons distinctes. Le choix de préserver toute la fenêtre peut ralentir le resserrement quand une livraison reste proche de la limite. Les tests vérifient la conservation des échantillons, la migration et l’absence de nouveau mouvement au rejeu. Sur ce PC, huit appels du juge sur un GLB procédural généré par le banc ont accepté le fichier avec les exigences de validité et de volume fermé, consigné un seul échantillon par seuil et laissé le niveau du registre isolé à zéro. La planche de quatre vues provient de `f3d` (`application/output/3d/juge/cliquet/20261129/validation-native/apercus/planche.png`). Cet essai porte sur le juge et le rendu du GLB procédural. La génération par modèle neuronal et les trajets natif, web/tunnel et CLI restent à valider séparément.

**Source réellement appliquée au mouvement (29 novembre 2026).** Le sous-processus de rig rend `source_bvh` après le transfert MIA/Mixamo d’un BVH fourni ou généré directement par MoMask, ou après le marqueur de réussite du transfert Blender/Rigify. Le pipeline lit ce reçu, vérifie que le fichier source existe et efface la référence si un mouvement procédural remplace le clip. Le contrôle de transfert peut ainsi mesurer le fichier exporté contre le BVH appliqué, y compris lorsque MoMask est appelé dans le sous-processus. Les voies native, web et CLI qui passent par ce pipeline partagent ce contrat. Le coût supplémentaire se limite à lire le reçu et à vérifier le chemin. L’instrument de mesure et son coût restent ceux de la vérification de transfert existante.

Vérification locale sur un rig du banc déjà produit. MoMask sur CPU a produit en 11,6 s deux variantes BVH dont les mesures de source sont exploitables. Le transfert natif de la variante IK sur le rig a exporté un GLB animé et déclaré ce BVH. La mesure retrouve 196 images sur 196 et 22 os appariés. Pour les os à un enfant, le 95e centile de l’écart directionnel est 0,00° à la précision du rapport. Pour tous les os confondus, il est de 19,126°. Le rapport local `application/output/3d/juge/cliquet/20261129/retarget/controle.json` et les quatre vues `f3d` sous `retarget/apercus/` documentent cet essai. Le rendu présente encore des défauts visibles sur les cheveux. La qualité de la consigne gestuelle et la comparaison entre générateurs restent ouvertes. Le test de branche MoMask interne substitue le moteur et le retarget pour vérifier la remontée du BVH quand le transfert réussit et son absence en cas d’échec. L’essai réel a fourni le BVH au rig explicitement.

**Sélection expérimentale de la source humanoïde.** Le générateur natif peut appeler `mouvement_source.choisir_la_source` avant la génération historique en activant `AURORA_SELECTION_SOURCE_MOUVEMENT=1` dans l’environnement du processus Python. Un BVH retrouvé pour une chorégraphie nommée garde la priorité. La même étape est disponible pour les appels natifs, web et CLI qui passent par ce processus. Elle réutilise la lecture structurée pour un mouvement dérivé de la demande. Un texte de mouvement explicite prend la priorité sur cette lecture. Le sélecteur compare les tirages et les raccords des moteurs installés, journalise les échecs de génération individuels et annonce le BVH retenu avec le chemin de `choix.json`. Si aucun candidat valide n’est disponible, l’audit consigne le motif et la voie de génération historique reprend. L’export de mouvement conserve comme preuve le BVH confirmé par le rig. Un candidat retenu par la géométrie peut avoir une phrase non vérifiée.

Cette voie reste désactivée par défaut. Plusieurs générations et appels au modèle de vision peuvent accroître fortement la latence et les besoins de mémoire. L’activation par défaut demande une comparaison avant/après sur les mêmes entrées après transfert au rig et rendu `f3d`, avec durée, mémoire maximale, défauts physiques et fidélité à la demande. Les tests de raccordement utilisent des moteurs substitués. La validation intégrale de l’option avec tous les moteurs et sur chaque interface reste ouverte.

**Mémoire du conditionnement HoloPart.** La préparation des masques assigne chaque point de conditionnement au point échantillonné le plus proche via un arbre k-d exact sur CPU. L’ancienne implémentation PyTorch formait une matrice des distances pour chaque lot. Pour le maillage de cinq pièces du banc, le tampon principal valait 3 355 443 200 octets par lot plein. Sur ce même GLB, les étiquettes de 512 points de contrôle concordent toutes avec le calcul exhaustif en double précision. Les égalités de distance et les arrondis proches des frontières peuvent produire des différences avec le calcul CUDA précédent. Les latents sont conservés en RAM entre la diffusion et le décodage, puis chargés un à un sur la carte. Une mesure de fidélité avec le nombre de pièces différent du nombre de patchs renvoie désormais un refus explicite.

Ce lot touche l’adaptateur local des pièces. L’adoption par les parcours natif, web/tunnel et CLI exige encore un rejeu complet avec cinq pièces décodées et contrôlées, l’examen `f3d` et la mesure du pic de mémoire CUDA, du temps, de la fermeture et de la fidélité visible. Le coût déplacé comprend l’index CPU et les transferts des latents. Le résultat du contrôle de voisins est dans `application/output/3d/juge/pieces/20261129/holopart_memoire/controle_voisins.json`.

**Traçabilité des pièces complétées.** HoloPart et la mesure de fidélité lisent les patchs dans le repère mondial du GLB. Le rapport de mesure associe chaque fichier `complete_<nom>.glb` au patch de même nom, quel que soit l’ordre des arguments. Un doublon, un nom absent ou une géométrie instanciée plusieurs fois empêche le calcul d’une fidélité attribuée à la mauvaise pièce. Le test inverse deux pièces séparées par une transformation glTF et vérifie leur faible écart après appariement. Le contrôle agit dans l’adaptateur de génération et de mesure partagé. Il ajoute une copie transformée de chaque patch sur CPU et prépare une preuve de fidélité par pièce avant raccordement aux parcours natif, web/tunnel et CLI.

**Vérification de la complétion HoloPart.** L’appel Python `completer_pieces` exige des GLB présents dans le dossier de sortie et vérifie la fermeture ainsi que la correspondance des pièces annoncées. Il expose les mesures de fidélité visible et de pénétration, qui restent à étalonner pour décider de l’adoption. La commande locale `generation_par_pieces.py verifier-completion --scene ... --dossier ... --sortie ... --apercus ...` reprend un rapport moteur existant et génère un rapport de contrôle indépendant. Si les aperçus sont demandés, chacun doit avoir quatre rendus `f3d`. Ce contrôle CPU et ce rendu ajoutent des lectures et du temps après l’inférence. Les tests ciblés vérifient, avec un moteur substitué, le refus d’un chemin annoncé mais absent et la mesure d’un GLB effectivement écrit. Le branchement de cette complétion dans les parcours de génération natif, web/tunnel et CLI reste à valider après le rejeu GPU.

**Intégrité de la livraison des scènes.** Le résultat d’une scène composée est vérifié à l’entrée de la finalisation partagée par l’application, le web et le CLI. Un fichier final, une maquette ou une vue de visite déclarée mais absente ou vide arrête la livraison même quand la mesure est désactivée. Après un refus, les chemins et fichiers d’une scène déjà rangée sont conservés pour le diagnostic. En mode `decide`, une panne du juge arrête la livraison et écrit sa cause dans le journal. Le mode d’observation conserve le résultat de génération avec la panne dans l’audit. L’événement `juge_mesure` n’est positif que si le verdict mesuré est `accepte`. Un verdict `incomplet` reste exposé séparément du résultat de génération. Le contrôle d’intégrité ajoute une lecture des métadonnées, sans charger le GLB en mémoire. Les tests substituent l’orchestrateur et le juge pour vérifier les chemins d’échec.

Pour la voie externe du bridge, un résultat terminal du pipeline portant `ok=false` et `regenerable=false` termine immédiatement le job avec sa cause. Une panne de validation déclarée définitive évite ainsi une nouvelle allocation GPU. Le test utilise un vrai sous-processus de test, compare une seule tentative pour ce refus aux deux tentatives d’un échec sans instruction de reprise, et contrôle l’absence d’URL de livraison.

Le reçu durable du pipeline associe les empreintes de la scène principale et des variantes déclarées (couleurs, visite, maquette, géométrie). Deux rôles qui pointent vers le même fichier ne déclenchent qu’une lecture. La vérification de reprise rejette le reçu si une variante a changé, même quand le GLB principal est intact. Le coût dépend des octets supplémentaires à lire, avec un tampon d’empreinte de 1 Mio. Le test écrit et relit un reçu réel avant de modifier uniquement la maquette.

**Diagnostic des échecs de script dans l’application.** Le résultat terminal de la demande de Notre-Dame du 29/11 indique que l’identité était établie. La génération s’est arrêtée avant toute production de GLB, sur l’indisponibilité du moteur d’images. Sur cette machine, `/queue` répondait tandis que `/system_stats` rendait HTTP 500 et le journal ComfyUI signalait une expiration de lancement CUDA. Lorsque le script sort en échec avec des lignes sur stderr, le transport partagé natif et web préfère maintenant le motif du résultat JSON explicite. Il conserve la sortie complète pour les parcours qui récupèrent un maillage de diagnostic. Le test utilise des sorties substituées avec à la fois un progrès d’identité et un refus terminal.

Le suivi du rendu FLUX ne considère une file ComfyUI vide que si ses listes d’attente et d’exécution sont présentes et lisibles. Une réponse mal formée ou une interruption du suivi annule la série de constats d’absence. Cela évite de relancer une inférence dont l’état est inconnu. Une erreur explicite de l’historique prime sur son indicateur de terminaison. Les tests substituent les réponses HTTP et vérifient ces cas. Le moteur de références commun conserve sa cadence et son budget de suivi. Il publie le temps d’attente ComfyUI toutes les 30 secondes par horloge monotone, avec un libellé d’attente et sans taux d’avancement supposé.

**Identité d’un sujet à travers ses états.** Après rétablissement de ComfyUI, le rejeu de Notre-Dame a produit une référence. Le juge visuel a reconnu le même monument dans les deux ancres, mais son vote négatif a pris des différences de restauration pour des preuves de deux identités et le pipeline a déclassé le sujet en catégorie. Le juge partagé demande maintenant les caractéristiques identifiantes stables et exige le fondement structuré `distinct_identity` pour un vote négatif. Une réponse négative qui évoque seulement un état, un angle ou un manque de visibilité s’abstient. Les anciens résultats dérivés du prompt précédent n’entrent pas dans ce cache. Le nombre de consultations et les budgets restent identiques. Les tests substitués vérifient le contrat de vote. Sur la paire exacte du rejeu, le modèle local a répondu trois fois `same_identity` avec la consigne corrigée. Le rapport est dans `application/output/3d/juge/rejeu_architecture/20261129/rejeu_jugement.json`. L’identité reconstruite et la livraison GLB restent à prouver sur les parcours natif, web/tunnel et CLI.

**Vues complémentaires pour une structure nommée.** Le premier rendu d’identité architectural peut recevoir une vue complémentaire déclarée vérifiée dans le dossier, après avoir réservé une image principale pour chaque sujet. Le plafond de quatre références reste commun. Les fichiers absents, non vérifiés ou attribués à un autre sujet sont écartés. Le prompt indique que cette vue montre la même structure, y compris au nouvel essai. Les tests injectent un dossier et vérifient les chemins et rôles réellement envoyés. Sur les photos de Notre-Dame, deux comparaisons façade/profil ont donné trois votes affirmatifs chacune. L’indépendance des prises de vue et la comparaison interne du groupe restent à établir avant admission automatique. Le rejeu complet précédent a atteint son délai sans GLB. Les preuves sont dans `application/output/3d/juge/rejeu_architecture/20261129/apres_identite/`. L’ajout d’une vue validée consomme un latent de référence de plus dans FLUX.

**Gargouille photographiée, constat du 1er décembre.** Le GLB de diagnostic montre des lacunes aux ailes et au socle sur la planche `f3d`. Le juge a mesuré 71 normales hors spécification sur 130 023 et un accord des contours internes de 0,0701 pour un minimum de 0,2443. La trace locale contient aussi une variable non définie dans le raccordement expérimental d’UltraShape après TRELLIS. La copie du PC corrige la référence employée et rend cet essai explicite via `AURORA_ULTRASHAPE=1` jusqu’à une comparaison mesurée. La correction des normales et la fidélité des reliefs sont des validations distinctes, à rejouer sur le même parcours photo. Rapports et planche sous `application/output/3d/juge/rejeu_gargouille/20261201/`.

**Précision maximale et budget jeu implicite.** L’audit du rejeu de la gargouille montre une réduction du fichier final de 615 453 à 134 999 triangles alors que le profil avait demandé la précision native. Au niveau de la livraison partagée, lorsque ce profil est actif et que l’usage jeu est implicite, le fichier principal garde sa densité. La copie `*_jeu.glb` est réduite séparément et n’est déclarée dans le résultat que si le budget est atteint. Une demande explicite de jeu suit son contrat antérieur. Cette distinction préserve le fichier que le juge principal mesure, au prix d’un export et d’un stockage supplémentaires. Le test vérifie l’identité octet par octet du modèle principal et le nombre de triangles de la variante. La reprise du fichier de jeu par les interfaces et la qualité sur une nouvelle génération restent à vérifier.

Le reçu durable attache aussi l’empreinte des fichiers `*_jeu.glb` déclarés. Le test modifie seulement la variante et confirme que la reprise refuse alors le reçu. Le hachage ajoute une lecture séquentielle du fichier réduit.

Le premier rejeu de la gargouille à partir de la référence conservée a terminé avec un GLB à 134 999 triangles accepté sur ses cinq exigences. L’accord des contours internes est de 0,6221, contre 0,0701 sur la première livraison refusée, et le fichier final ne présente aucune erreur glTF. Les quatre vues `f3d` sont dans `application/output/3d/juge/rejeu_gargouille/20261201/reconstruction/apercus/planche.png`. Des ouvertures restent visibles aux ailes. Les deux générations ne constituent pas un essai à entrée strictement identique et ne permettent pas d’attribuer l’écart à une étape unique. Le rejeu en densité native reste à comparer.

**Récupération des normales à la source.** L’export du lissage Taubin conserve ses normales valides. Une normale annulée est reconstruite avec le plus grand triangle incident non dégénéré du même îlot UV, sur la géométrie finale. Si aucune direction ne peut être démontrée, l’étape refuse cet export. Le test vérifie les vecteurs exportés sur un cas de directions qui s’annulent. Les 71 normales invalides du premier GLB de gargouille étaient exactement nulles, chacune avec au moins un triangle incident d’aire positive. L’origine exacte dans ce premier run reste inconnue faute de maillage intermédiaire conservé. Dans le nouveau run en précision maximale, le maillage brut TRELLIS comporte 615 453 faces et passe le contrôle glTF sans erreur. Le rapport est dans `application/output/3d/juge/rejeu_gargouille/20261201/reconstruction/fichier_intermediaire.json`. Le verdict final et la fidélité des reliefs restent à vérifier séparément.

La corroboration des vues alternatives peut être activée par `AURORA_IDENTITE_VUES_ALTERNATIVES=1`. Une composante secondaire admissible est examinée par trois comparaisons entre ses deux sources et les deux ancres de l’identité établie. Les décisions positives exigent une majorité stricte avec fondement explicite et sans vote contradictoire. Le journal conserve les preuves et les abandons. Le coût maximal est de deux groupes examinés par sujet, avec trois comparaisons par groupe. Les dossiers existants restent lisibles. Un rejeu réel doit confirmer le groupe complet puis mesurer la fidélité des vues latérales avant activation par défaut.

Le rejeu adaptatif HoloPart a exporté ses cinq GLB et cinq planches `f3d`, réservant 9438 Mio au pic avec les lots natifs de 50 000 points. Il a été refusé avec quatre pièces fermées sur cinq et des arêtes non variétés sur une pièce. Aucun gain du repli mémoire n’est attribué à ce rejeu puisqu’il n’a pas réduit la taille de lot.

Sur le GLB historique de la place avec fontaine, `f3d` a produit les quatre vues et le juge a refusé la présence de huit images en double. L’exigence `scene_coherente` figure dans les exigences non jugées sur cette version. Ce rejeu ne démontre pas la réussite d’une génération de scène ni la parité des interfaces. Les preuves sont sous `application/output/3d/juge/livraison_scene/20261129/`.

Sur le rejeu HoloPart à cinq pièces, le conditionnement a terminé. La diffusion a échoué sur une allocation CUDA de 32 Mio, avec environ 146 Mio libres selon l’erreur du moteur. Aucun GLB n’a été produit, ce que le rapport de vérification a confirmé. Le pic complet et la qualité des pièces restent non mesurés.

**Verdict 3D conservé en mission CLI (29 novembre 2026).** Le résultat de `generate_3d` transmet l’objet `juge` du rapport du moteur après vérification du GLB. Le verdict reste consultable dans le résultat récupéré après interruption ou réutilisé. Le statut de l’outil décrit l’achèvement du transfert, et le champ `juge.verdict` indique le résultat des mesures. Les anciens reçus qui ne contiennent pas ce champ restent lisibles. L’application et le web lisaient déjà le verdict dans la réponse du pipeline. Les tests ciblés vérifient un verdict incomplet, une sortie standard tronquée et la reprise sans relancer la génération. Ce changement ajoute uniquement la sérialisation du verdict existant. Le trajet complet par tunnel reste à tester.

**Synthèse du banc 3D.** `bilan_banc.json` compte les annonces positives, quatre états du juge et les cas qui réunissent verdict accepté et planche `f3d`. Les planches du banc sont écrites sous `apercus/`. La synthèse conserve son champ historique `annonces_ok`. Sur une copie d’une sortie historique du créneau multi-matières, le rejeu compte une annonce positive et zéro acceptation, malgré les quatre vues rendues. Le juge relève un écart de cote relatif de 17,85 % pour un maximum de 2 % et 542 000 triangles environ pour une cible de 135 000. Le rejeu remesure les mêmes octets sans générer de modèle ni recalibrer les seuils.

**Diffusion et décodage HoloPart par phases.** Le moteur conserve la boucle native de diffusion et déplace le conditionneur et le transformeur avec les hooks d’offload. Au décodage, seuls les modules utilisés du VAE montent sur CUDA. Le rejeu à cinq patchs a terminé la diffusion et écrit quatre GLB, tous rendus sous quatre angles avec `f3d`. Le lot complet a échoué sur une allocation de 392 Mio dans le VAE. Les preuves sont sous `application/output/3d/juge/pieces/20261129/holopart_etage/`. Le nouvel adaptateur conserve les points, les poids et les profondeurs de grille, et réduit de moitié la taille des lots du VAE après une allocation CUDA échouée. Il conserve la taille qui fonctionne pour les appels suivants et la reporte. Cela peut augmenter la durée et déplacer de faibles arrondis numériques selon les dimensions de lot. Le test déclenche une panne substituée et vérifie les tailles transmises. Le rejeu complet avec ce repli et la validation des cinq pièces restent requis avant adoption par le pipeline de génération.

**Arêtes non variétés dans une complétion.** Le contrôle des quatre GLB du rejeu partiel a mesuré 72 à 511 composantes par pièce. Les quatre étaient fermées au sens du comptage des arêtes libres et l’une portait une arête incidente à plus de deux faces. La vérification de complétion exige désormais aussi zéro arête de cette catégorie et indique la pièce fautive. Ce seuil découle de la définition d’une surface fermée à arêtes variétés. La vérification réutilise les mesures déjà calculées, sans coût GPU supplémentaire. Le test utilise deux volumes fermés qui partagent une arête et confirme le refus. Les composantes restent mesurées séparément, et leur sémantique par pièce reste à valider avant adoption. Les résultats partiels sont dans `application/output/3d/juge/pieces/20261129/holopart_etage/mesures_partielles.json`.

**Aire des composantes HoloPart.** Le nombre de composantes est complété par la part d’aire de la plus grande composante, calculée sur la topologie soudée existante. Un résidu de surface minuscule et une moitié de pièce détachée peuvent ainsi être distingués sans nouveau seuil. Sur les quatre complétions partielles, la composante principale passe respectivement de 67,2 à 75,1 %, 31,6 à 95,2 %, 15,4 à 55,8 % et 10,8 à 40,4 % par rapport à leurs patchs. Les deux dernières complétions gardent donc une part importante d’aire hors de la composante principale. La mesure ajoute une somme des aires de faces par composante sur CPU. Le test la compare à un rapport d’aires connu. Relevé local sous `application/output/3d/juge/pieces/20261129/holopart_etage/fragmentation_par_aire.json`. Pour l’adoption, cette mesure doit être rapprochée de la fidélité visible et des parties réellement demandées.
**Outil de fabrication STL (29 novembre 2026).** Le module natif `application/python-services/solide_imprimable.py` relit un maillage, reconstruit un volume et écrit le STL en millimètres. La grille est bornée par le budget mémoire. L’extérieur est la région libre reliée au bord de la grille. Les triangles les plus proches de ses nœuds définissent la frontière utilisée des deux côtés du champ signé. Ce choix empêche un feuillet interne masqué de déplacer la frontière reconstruite. Il ajoute une passe de distance quand des triangles sont exclus, sans conserver simultanément les deux champs. Les détails sous le pas de grille et les fentes comblées sont signalés. Le matériau, les supports et les paramètres d’une imprimante restent hors de cette vérification.

Sur le cas connu de la coque double à lèvre, le volume est passé de 516,0889 à 518,9872 cm³ pour une référence de 519,0926 cm³ et une tolérance de 0,3084 cm³. L'instrument trouve le STL fermé et orienté. Deux paires signalées par son test flottant ont été examinées en arithmétique exacte, sans intersection confirmée. L'exécution du module sur CPU a produit sept vues de l'entrée et sept du STL avec `f3d` en rendu logiciel. Les résultats et rendus locaux sont sous `application/output/3d/juge/solide_livraison_20261129/`. L’entrée est un cas analytique. Le même outil a refusé un fauteuil du banc malgré une coque fermée et zéro intersection mesurée : 6,4 % de surface manquante pour un plafond de 5 %, à 30 Mo de budget de grille. À 60 Mo, le manque descend à 5,7 %, toujours refusé. Le fichier refusé et ses vues sont conservés comme preuves. Le module dispose d’un point d’entrée en ligne de commande sur le PC. Le branchement à la livraison native, au web/tunnel et au CLI distant reste ouvert.

**Continuité au démarrage de ComfyUI pour le 3D (29 novembre 2026).** Une demande de démarrage au pont est lancée pendant que le pipeline sonde directement le moteur. Le passage au rendu dépend de la réponse du moteur, même si le pont travaille encore. Une seule fenêtre d’attente est ouverte et son temps écoulé est envoyé dans la progression. Ce contrat vaut pour les voies utilisant cette préparation de référence. Le test bloque volontairement la réponse du pont et vérifie que le moteur devenu disponible débloque le pipeline. L’essai de Notre-Dame sur une référence déjà validée reprend après cette étape et ne mesure donc pas un démarrage à froid.

**Progression du moteur de secours Hunyuan3D.** Le rejeu de Notre-Dame a atteint ce moteur et son processus utilisait la carte alors que le journal restait silencieux. Hunyuan3D publie désormais le temps écoulé via le même exécuteur que TRELLIS.2. Son délai d’exécution reste configurable avec `AURORA_HUNYUAN_TIMEOUT_S`. Ces messages attestent que le sous-processus est encore attendu ; la livraison dépend du résultat du moteur et du juge.

**Avis visuel et verdict mesuré sur Notre-Dame.** Le premier essai du rejeu a produit et texturé un maillage de 100 000 faces. Le juge visuel a donné 95/100. Le juge mesuré a ensuite refusé `volume_ferme` : forme de plaque, avec une ouverture arrière visible dans la planche `f3d`. Le pipeline a archivé cet essai et engagé le suivant. Les preuves locales sont sous `application/output/3d/juge/rejeu_architecture/20261129/continuite_TnVXJA/`. Le journal de progression nomme désormais le score « avis visuel ». Le contrôle mesuré et le rejet gardent leurs conditions actuelles.

**Orientation des vues fournies.** En cas d’échec du classificateur, le pipeline garde la première image comme référence principale. L’ordre des fichiers ne désigne aucune vue arrière ou latérale. Un classement valide ne peut fournir que des chemins d’entrée et une image ne peut occuper deux orientations. Le test couvre la réponse absente ou en échec ainsi qu’une image dupliquée entre la référence et une vue secondaire. Les angles ainsi retenus restent des classifications, dont la justesse doit être vérifiée sur de vraies vues.

Suite du chantier du § 1.48. Tout ce qui suit est du code du dépôt avec ses tests, sauf mention « observé » (mesure sur des fichiers réels) ou « non prouvé de bout en bout » (logique testée, chaîne complète pas encore rejouée sur la carte graphique).

**Banc de référence du 21/11 (observé, avant les corrections de cette section).** `python -m banc_3d.lanceur --sortie application/output/3d/banc/20261121_base --tour 0 --essais 1`. Sur les douze premiers créneaux, six annonçaient un succès et six un refus ; aucun ne tient toutes ses exigences une fois mesuré :

| Créneau | Annonce du pipeline | Ce que la mesure dit |
|---|---|---|
| photo en buste | succès | un fragment flottant (0,009 % de la surface) ; le reste tenu |
| portrait sombre | refus (vision) | fidélité manquée : ΔE 24,8, contours internes 0,04 |
| plusieurs photos, vérité connue | refus (vision) | volume, fragments et texture tenus ; échelle non livrée |
| objet à plusieurs matières, mécanisme imprimable | échec en 3 min | « CUDA error: out of memory » d'Ollama |
| récipient et liquide | succès | une seule matière transmissive pour tout l'objet |
| personnage connu | échec en 3 min | identité « non établie » alors que huit images concordaient |
| personnage inventé | échec en 34 min | une description prise pour un nom, quinze personnes différentes « établies » |
| personnage animé, quadrupède, machine | succès | rig : étirement 83 à 169 sous pose d'épreuve (au plus 4,7 sur un rig professionnel), squelette humanoïde posé sur le quadrupède et la machine |
| créature inédite | succès | fichier animé compressé en Draco, illisible sans décodeur |

**Instruments du juge (`application/python-services/juge_3d/`).** Chacun mesure et ne juge pas ; `mesurer(source) -> dict` porte `schema`, `mesurable`, `limites` ; processeur seulement.

- `solidite.py` : s'y ajoute la distinction entre un fragment qui flotte à côté du sujet et une **inclusion** enfermée dans le corps (un fragment pris entre deux surfaces du corps sous toutes les directions examinées). Observé : `MosquitoInAmber` (Khronos) passe de 1 105 fragments « flottants » à 1 105 inclusions.
- `rendu.py` et `fidelite.py` : rendu de mesure orthographique sans éclairage (albédo glTF en lumière linéaire), puis fidélité à la référence détourée — caméra retrouvée par la silhouette puis affinée par les contours internes, recouvrement des silhouettes, ΔE2000 à deux échelles avant et après retrait d'un gain global de lumière, accord des contours internes, rapport de détail.
- `texture.py` : matériaux et part de surface de chacun (dont transmissive et opaque), densité de texels, étirement du dépliage, part non peinte, netteté par direction, coutures, variation de matière.
- `rig.py` : le rig est mesuré en le **posant** — étirement pondéré par l'aire, triangles retournés, fissures, variation de volume, déplacement parasite loin de l'articulation éprouvée, captation au repos, symétrie par la géométrie, continuité des poids, squelette décrit contre le standard humanoïde et les 52 formes ARKit.
- `mesures.py` lance les instruments utiles une fois chacun (une panne est un rapport non mesurable avec sa trace) ; `etalonnage.py` mesure un lot de fichiers connus.
- Écrits par un sous-agent, attaqués par un second, réparés : 33 défauts trouvés sur ces trois instruments, les bloquants corrigés. Tests : `tests_agi/test_juge_3d_*.py` et leurs `*_contre.py`.

**Verdict (`exigences.py`, `controles.py`, `verdict.py`, `seuils.py`).** Une exigence est un nom porté par la demande ; elle rassemble des contrôles, chacun une mesure, un sens et un seuil inscrit au registre avec son **origine**.

| Exigence | Ce qui est contrôlé |
|---|---|
| `fichier_valide` | le fichier se lit et contient des triangles |
| `volume_ferme` | forme mesurée « volume » ; part des rayons qui voient l'intérieur d'une paroi ≤ 0,01 |
| `sans_fragment` | aucun fragment flottant |
| `echelle_reelle` | écart à la cote demandée (sur son axe) ou à la plage plausible ≤ 2 % |
| `texture_360` | étirement ≤ 4, dépliage écrasé ≤ 0,1 %, netteté du dos et des côtés ≥ 0,33 de la face, densité du dos ≥ 0,7 |
| `matieres_par_zone` | écart-type de rugosité ou de métallicité ≥ 0,05 |
| `transparence_reelle` | une matière transmissive ≥ 1 % de la surface et une matière opaque ≥ 1 % |
| `fidelite_reference` | recouvrement ≥ 0,90, référence non couverte ≤ 0,10, modèle hors référence ≤ 0,05, ΔE ≤ 12, contours ≥ 0,10 |
| `rig_complet` | tous les sommets pondérés, aucune fissure, étirement et triangles retournés au repos et sous épreuve, déplacement parasite, captation ; squelette humanoïde, doigts et visage quand la demande les attend |

- Origine des seuils : une définition, ou l'**étalonnage du 21/11** (`audit/3d_2026-11-21/I_etalonnage_instruments.json`, 27 fichiers : douze références professionnelles ouvertes Khronos, les livraisons du banc, les coques connues). Les seuils de départ sont posés au niveau du pire fichier professionnel mesuré.
- Les seuils de définition et les rapports qui dépendent du contenu du sujet sont **hors du cliquet** (`resserrable=False`). Les autres ne se resserrent que sur des livraisons acceptées (§ 1.48).
- Une mesure absente manque son contrôle. Une exigence sans contrôle écrit rend le verdict « incomplet », jamais « accepté ». Restent sans contrôle à cette date : `style_respecte`, `scene_coherente`, `matiere_animee`, `physique_secondaire`, `aucun_voisin`, `fidelite_identite`, et, tant que leurs instruments ne sont pas intégrés, `mouvement_juste`, `mecanisme_juste`, `imprimable`, `pret_jeu`, `pret_film`, `fidelite_geometrique`.
- `juger_une_livraison(statique, anime, exigences)` juge la fidélité sur le modèle statique (pose de la référence), le rig et le mouvement sur le fichier animé, et tout le reste sur les deux.

**Le juge décide de la livraison (`juge_livraison.py`, fin de `run_pipeline`).**

- Les exigences viennent de faits de la demande : sujet unique, forme attendue (un être vivant est un volume ; sinon la lecture faite à l'étape du volume ; sans raison de croire le sujet mince, un volume), texture présente, référence détourée, fichier animé livré.
- Réparation exacte avant le jugement : `fragments_flottants.py` ôte les triangles des débris de la liste d'indices, sans toucher aux sommets, aux coordonnées de texture ni aux textures ; au-delà de 2 % de la surface ce n'est plus un débris et rien n'est retiré. Observé sur le buste du banc : une lamelle entre une mèche et la veste retirée, rendus f3d avant et après dans `application/output/3d/juge/reparations/20261121_fragments/`.
- La porte de vision (`perfection_gate`) répare toujours et donne son avis ; elle ne décide plus.
- Un refus ne déclenche un autre tirage que si tout ce qui manque dépend du tirage (solidité, texture, fidélité). Un défaut du système reviendrait à l'identique.
- Modèle statique tenu et fichier animé refusé : le modèle est livré, le mouvement est retiré de la livraison et la raison est écrite (`mouvement_refuse`, `rigging_message`).
- `AURORA_JUGE_MESURE` : `decide` (défaut), `avis` (mesuré et consigné, la porte de vision décide), `0` (coupé). Le verdict est écrit dans `journal/verdict_mesure.json`.
- Non prouvé de bout en bout à cette date : aucune génération complète n'a encore été rejouée avec ce branchement.

**Pannes du banc corrigées à la source.**

- **Mémoire graphique** (`memoire_gpu.py`) : un seul endroit pour rendre la mémoire que ComfyUI et Ollama gardent, attendre qu'elle soit réellement libre et dire ce qui a été obtenu. La lecture des exigences d'assemblage fait de la place avant de choisir son modèle et recommence une fois après un manque de mémoire.
- **Aiguillage vers l'ingénierie** (`lecture_demande.py`) : `conception` exige `conception_justification`, des mots exacts de la demande qui parlent de fabrication, de fixation, de cotes ou de mécanisme. Deux réponses sans appui écartent la conception sans perdre le reste de la lecture.
- **Nom propre** : la consigne de lecture dit qu'un métier, un rôle, une espèce ou une description ne sont pas des noms.
- **Vote d'identité** (`identite_visuelle.py`) : la référence de hasard n'est plus le reste de la même recherche mais des **témoins de même nature**, cherchés sans le nom ; puis l'**épreuve des ancres** demande si deux sources indépendantes montrent le même individu. Une catégorie n'est déclarée que sur un « individus différents » du juge ; le pipeline traite alors le sujet comme générique et continue (`AURORA_IDENTITE_EPREUVE=0` coupe l'épreuve).
- **Livraison sans perte** (`blender_bridge.py`) : la compression Draco du fichier animé est coupée par défaut (`AURORA_GLB_DRACO=1` la rend).
- **Un style ne décrit pas le sujet** (`agi_core/prompt_intelligence.py`, `enhance_flux_prompt`) : observé sur le créneau « style à facettes », « un camion de pompiers en low-poly » recevait un gabarit de personnage voxel (tête, cheveux, membres, socle) ; la référence dessinée était un personnage à corps de camion, le maillage une plaque en lambeaux, et la porte de vision lui donnait 95/100. Les gabarits de style ne disent plus que la matière et la construction ; les garde-fous de style écrits pour des personnages ne vont qu'aux sujets qui ont un corps ; le contrat de fidélité se calcule sur les mots de la demande et non sur le texte enrichi.
- **Échelle réelle** (`lecture_demande.py`, `echelle_reelle.py`) : la cote donnée par la demande (« 15 cm de haut ») est lue sur ses mots, jamais estimée, rendue en mètres sur son axe (`cote_m`), appliquée aux fichiers livrés par un nœud racine qui laisse la géométrie intacte, puis jugée (`echelle_reelle`).
- **Tests** (`tests_agi/conftest.py`) : toute connexion aux serveurs de modèles locaux est refusée pendant les tests (`AURORA_TESTS_MODELES=1` l'ouvre). Observé : `enhance_flux_prompt` interroge un modèle de 30 milliards de paramètres (`faithful_scene_prompt._identifier_via_llm`) même avec `AURORA_DISABLE_PROMPT_LLM=1`, question à laquelle la lecture de la demande a déjà répondu.
- Non prouvé de bout en bout : ces corrections sont testées sur des entrées simulées ; le rejeu des créneaux concernés par le pipeline natif est lancé dans `application/output/3d/banc/20261121_corrige/`.

**Banc.** `mesurer_la_livraison` appelle le verdict sur le modèle statique et le fichier animé, avec la référence détourée, la vérité terrain et sa cote quand elles existent ; le corpus porte les attentes de chaque créneau et, par sujet, la cote demandée ou la taille plausible. `--rejuger` remesure un banc déjà joué sans rien générer.

**Limites connues.**

- Le rig lui-même n'est pas corrigé : toute demande animée voit son mouvement refusé tant que les poids et le choix du squelette ne sont pas refaits.
- L'ancien juge `representative_judge_oracle.py` n'est pas archivé : `auto_rl/dual_vm_orchestrator.py` l'importe encore pour son audit des treize modules.
- Un fichier compressé en Draco n'est pas relu par les instruments.
- Sans dimension dans la demande, le fichier garde la taille arbitraire de la reconstruction : aucune taille réelle n'est estimée.
- Les styles qui changent la forme (facettes, blocs, matière unique) ne sont portés que par l'image de référence : aucun traitement géométrique ne les garantit, et `style_respecte` n'a pas d'instrument.
- La fidélité à une référence sans canal alpha passe par un détourage refait au moment du jugement.

### 1.50 Rejeu des créneaux corrigés par le pipeline natif, et ce qu'il a fait corriger — 21 novembre 2026 (suite)

**Rejeu (observé).** `python -m banc_3d.lanceur --sortie application/output/3d/banc/20261121_corrige --tour 0 --essais 1 --creneau …` sur sept créneaux, puis `--rejuger`. Plus aucun abandon : les sept demandes livrent un modèle (les deux objets conçus ne tombent plus sur un manque de mémoire, le personnage connu et le personnage inventé passent l'étape d'identité). Verdict mesuré, silhouette en avis :

| Créneau | Verdict | Ce qui manque |
|---|---|---|
| sculpture, 15 cm de haut | incomplet | rien de jugé ne manque : volume, fragments et **échelle réelle** tenus ; style et impression non jugés |
| personnage connu | incomplet | rien de jugé ne manque, mais l'identité est FAUSSE (voir plus bas) et `fidelite_identite` n'a pas de contrôle |
| mécanisme imprimable | refusé | échelle (aucune taille donnée) ; passé par la voie visuelle : la vis centrale manque |
| objet à plusieurs matières | refusé | transparence (tout l'objet transmissif), dépliage étiré (31 pour 4), échelle |
| personnage inventé | refusé | rig (étirement 44,5 pour 5, captation 0,31 pour 0,02) |
| photo en buste | refusé | contours internes 0,07 pour 0,10 : le modèle est livré penché (pose retrouvée à 26° de hauteur) |
| style à facettes | refusé | forme « plaque » |

**Lecture de la demande, validée par le vrai modèle** (dix demandes, `application/output/3d/juge/lecture/20261121/`) : conception justifiée par des mots de la demande (étau : oui, « vis de serrage » ; lanterne : non) ; une description n'est plus un nom (« exploratrice polaire ») ; cote lue sur son axe (« 15 cm de haut », « 20 cm de large ») ; nouveaux champs `usages` (impression, jeu, film, web, chacun justifié par des mots de la demande — « à imprimer en 3D » n'est plus lu comme un style « figurine »), `taille_usuelle_m` (fourchette ESTIMÉE par le modèle, distincte de la cote) et `style.construction` (facettes, blocs). Observé : cinq minutes par lecture quand la machine est chargée par d'autres travaux.

**Corrections tirées du rejeu (code et tests ; non rejouées de bout en bout à cette date).**

- **Silhouette en avis** (`exigences.py`, `controles.py`) : les trois contrôles de silhouette refusaient chaque livraison, bonnes reproductions comprises (recouvrement 0,81 à 0,90), et séparaient à peine celles-ci des mauvaises (0,74 et 0,77). L'instrument mesure avec une caméra orthographique ; une référence dessinée est en perspective. Un contrôle dont l'instrument a un biais connu porte désormais `avis` : il affiche mesure et seuil sans le droit de refuser. Aucun seuil n'a bougé ; couleur et contours internes décident toujours.
- **Référence détourée** (`juge_livraison.reference_detouree`) : la référence est cherchée là où la livraison l'a rangée ; un détourage impossible rend son motif, écrit dans l'audit (`juge_reference`).
- **Style, source unique** (`enhance_flux_prompt(style_demande=…)`) : le style lu dans la demande pilote seul les indications de style de la consigne d'image. Sans mot de style, le rendu est réaliste ; le classeur de styles lit les mots de la demande, plus le texte enrichi (il y trouvait « anime » dans la liste des exclusions).
- **Identité déjà lue** (`faithful_scene_prompt.detect_facets(identite=…)`) : le contrat de fidélité ne redemande plus à un second modèle si la demande nomme quelqu'un.
- **Moteur de forme** (`moteurs_de_forme`) : il ne se choisit plus sur des mots de la demande (« car », « voiture », « machine »… cherchés comme sous-chaînes, plus tout sujet classé véhicule). Un seul moteur principal ; l'autre sert de repli ou sur demande explicite.
- **Matières par zone** (`zones_en_primitives.py`, `glb_material_writer.apply_manifest`) : quand deux zones masquées visent le même matériau, la primitive est découpée, une primitive et un matériau par zone, mêmes accesseurs de sommets. Observé sur les deux fichiers réels : part opaque 0 → 0,35 (verre à pied) et 0 → 0,76 (lanterne). La garde d'intégrité géométrique compare les triangles (`maillage.memes_triangles`) et un fichier aux matières par zone ne reçoit plus de profil optique global (`pbr_cartography.matieres_portees_par_zone`).
- **Mémoire graphique** (`memoire_gpu.avec_reprise`) : la lecture de la demande et le moteur de scènes rendent la mémoire des autres programmes et rechargent le MÊME modèle après une panne, au lieu d'échouer ou de se replier sur un modèle plus petit. Observé sur le banc : les deux scènes (intérieur, extérieur) n'avaient rien construit pour cette raison.
- **Échelle par défaut** : sans cote dans la demande et sans photo, le fichier prend la taille habituelle estimée du sujet ; l'audit dit `estimee` et le juge n'en fait pas une exigence.
- **Usages** : les usages dits par la demande deviennent des exigences (`imprimable`, `pret_jeu`, `pret_film`).
- **Autres voies** : les scènes composées et les assemblages d'ingénierie passent devant le juge dans l'enveloppe `run_pipeline`.
- **Meilleur essai** (`essais_generation.py`) : chaque essai refusé est mis de côté entier avec son nombre de contrôles manqués ; si aucun n'est accepté, celui qui en manque le moins reprend la place du dossier du run.

**Banc de référence rejugé (observé).** Les dix-sept créneaux sont refusés par le verdict mesuré ; cinq n'avaient rien livré, les deux scènes comprises.

**Chantiers ouverts, dans l'ordre de leur poids mesuré.**

1. Rig : poids de peau recalculés par distance géodésique et riggeur neuronal pour toute morphologie (en cours, sous-agents).
2. Identité : une affiche de foule a été retenue comme identité d'un personnage connu ; le juge « même individu » a expiré trois fois à 90 s (en cours).
3. Fidélité : caméra de mesure en perspective, puis réétalonnage et retour des contrôles de silhouette à la décision (en cours).
4. Instruments à intégrer : mouvement, impression, fichier, vérité terrain ; scène ; style géométrique et son traitement (en cours).
5. Dépliage de texture refait quand l'étirement est mesuré (médiane 18,7 sur une lanterne aux arêtes multiples).
6. Contrôle de `fidelite_identite` et de l'orientation du modèle livré.
7. Choix du moteur par la mesure quand la forme est refusée ; raffinage de forme (UltraShape) ; vues multiples par édition d'image.
8. Jugement du fichier composé après les matières (émissions, liquide contenu) ; affichage du verdict dans l'interface.

### 1.51 Module 3D : assemblages conformes dès le premier passage (vérificateur complet, sous-ensembles, sangle) — 5 décembre 2026

Défaut signalé : le châssis de drone quadrirotor (§1.41) n'était conforme qu'en repassant une lecture déjà faite. La lecture « relue » du 14 novembre ne passait que parce que le défaut de motifs avait été corrigé entre-temps ; aucun run de bout en bout n'avait abouti. Les dossiers `application/output/3d/assemblages/` cités au §1.41 n'existent plus sur le poste (constaté le 4 décembre) : causes établies en rejouant le moteur sur des lectures de drone écrites comme celles du modèle.

**Causes mesurées.**
- Le vérificateur de lecture (`verifier_constructible`) ne contrôlait que le placement, les contacts et les liaisons à blanc. Gamme de montage, interférences, pièces fixées, ligaments et cinématique n'étaient mesurés qu'après, dans `concevoir`, sans retour au modèle. Une lecture plateau + 4 bras + 4 supports collés + 4 moteurs vissés était acceptée puis déclarée non conforme : les 16 vis M3 entrent par-dessous le support et le bras, déjà posé, barre leur trajet.
- Les écarts renvoyés gardaient les 4 premières erreurs, soit les 4 exemplaires d'un même défaut (`moteur_1`…`moteur_4`), dans des noms que la lecture ne contient pas. Les autres défauts n'apparaissaient qu'au tour suivant, sur un budget de 4 tours.
- Une batterie achetée sans trous refusait vis, boulon, aimant et clip : seule la colle passait, non démontable.
- « Support moteur trop mince sous la tête (5.0 mm) » ne disait pas l'épaisseur exigée.

**Corrections à la source (aucune règle propre à un sujet).**
- `engineering_assembly_pipeline.calculer` : toute la conception et tous les contrôles sans écrire de fichier (≈ 10 s sans rendu). Le vérificateur l'exécute sur chaque lecture et traduit en consignes les contrôles corrigibles par la lecture (liaisons, pièces fixées, collisions, blocages de montage, charnières, ligaments) via `ecarts_de_conception`. Les conséquences d'une liaison échouée ne sont pas répétées. Solides fermés et articles normalisés relèvent du moteur et ne sont pas renvoyés. Le calcul accepté est réutilisé par `concevoir` (clé : exigences sérialisées), donc aucune conception n'est faite deux fois.
- Messages au modèle dans les noms de SA lecture (`_noms_de_lecture` : exemplaires et liaisons répétées ramenés à leur `base_id`, désormais porté aussi par les liaisons de motif). Un défaut n'apparaît qu'une fois, et jusqu'à 6 défauts distincts sont renvoyés en un tour.
- `engineering_assembly_checks.gamme_de_montage` : quand une fixation est barrée une fois en place (trajet d'insertion ou accès outil), les pièces de sa liaison sont prémontées à l'établi. Seules les pièces du groupe y font obstacle, et les fixations internes y sont posées avec contrôle de l'outil. Le sous-ensemble rejoint ensuite sa place par une translation libre. La gamme gardée est celle qui laisse le moins de blocages, avec les étapes « Prémonter à l'établi le sous-ensemble… ».
- Liaison `sangle` (`engineering_mates.liaison_sangle`) : sangle auto-agrippante qui plaque la pièce tenue sur la pièce porteuse sans l'usiner. Seule la porteuse reçoit deux fentes par sangle, avec un ligament contrôlé jusqu'au bord de la face. La largeur est prise dans les largeurs commerciales (`normes.SANGLE_LARGEURS`), et la direction et la position évitent les autres pièces et les fixations déjà posées. Le refus est chiffré quand la porteuse ne dépasse pas assez. La sangle se pose souple, sans trajet rectiligne (`NORMES_SOUPLES`). C'est aussi le repli justifié d'une liaison démontable vers un achat sans trous. Elle figure dans le contrat et la consigne de lecture, avec des synonymes (velcro, scratch…).
- Message chiffré « au moins X mm pour loger la tête M3 ».

**Vérifié le 5 décembre** (dans le cloud, moteur natif, rendus par libf3d 4.0.1 hors écran avec les options de `engineering_assembly_export.rendre`, PNG regardés un par un). Le drone complet (plateau 120×120×4, 4 bras, 4 supports collés, 4 moteurs 2205 vissés dans leurs filets, batterie 3S sanglée) est accepté par le vérificateur et conçu conforme, les 9 contrôles passés : 2 sangles de 20 mm, 4 fentes, moteurs vissés à l'établi puis collés. `tests_agi/test_assemblage_premier_passage.py` : 8 tests (sous-ensemble, « accepté ⇒ conforme », collision renvoyée avant le verdict, écarts regroupés et chiffrés, sangle, repli aimant → sangle avec batterie intacte, refus chiffré, contrat de lecture). `test_engineering_assembly.py`, `test_assemblage_memoire.py` et `test_mecanisme_traversant.py` passent ; un test adapté : une vis démontable demandée sur une batterie sans trous devient une sangle.

**Non établi et limites.**
- Aucun run réel avec le modèle local depuis ces corrections : la variabilité de la lecture rapide reste à mesurer sur le poste (`python -m application.engineering_assembly_pipeline --demande "…"`).
- Capacité de maintien des sangles non estimée (à lire sur la fiche de l'article). Bande modélisée comme une boucle rectangulaire de 2 mm.
- Sous-ensembles déclenchés seulement par une fixation inaccessible ; pas de recherche générale de sous-ensembles.
- Dans l'animation, les pièces d'un sous-ensemble rejoignent leur position finale étape par étape, et non d'un bloc.

### 1.52 Module 3D : composants du commerce dessinés pour de vrai, pièces fabriquées finies — 5 décembre 2026

Défaut signalé sur le drone du §1.51 : esthétique pauvre ; batterie, moteurs et hélices réduits à des pavés et des cylindres.

**Principe.** L'ingénierie reste sur l'ENVELOPPE déclarée par la lecture : contacts, liaisons, contrôles et masses. Le rendu, lui, montre le composant réel. `application/engineering_composants.py` est une bibliothèque paramétrique par catégorie de composant du commerce, déclarée par la lecture (champ `categorie`, avec synonymes) : `moteur_brushless`, `helice`, `batterie_lipo`, `carte_electronique`, `moteur_pas_a_pas`, `servomoteur`, `roulement`.
- Moteur sans balais : embase en croix, stator bobiné visible dans le jour, cloche chanfreinée et ajourée, aimants, axe et écrou.
- Hélice : pales vrillées à pas constant (P ≈ 0,45 D), corde maximale vers 30 % du rayon, profil mince cambré, moyeu et écrou d'arbre.
- Batterie LiPo : pack souple gainé, étiquettes, fils silicone rouge et noir, connecteur de puissance, prise d'équilibrage.

Chaque modèle est mis à l'échelle de l'enveloppe et y tient toujours, donc aucun contrôle n'est faussé. Il porte plusieurs matières PBR, est usiné comme l'enveloppe (trous existants) et exporté en plusieurs primitives glTF. Une hélice se monte sur l'arbre de son moteur (liaison du fabricant), jamais dans ses trous d'embase. Pièces fabriquées posées à plat : coins du contour adoucis selon le procédé (`RAYON_ARETE_PROCEDE`), sauf sur les panneaux d'un bac et les pièces sur chant.

**Vérifié le 5 décembre.** Drone complet (plateau, bras, supports, 4 moteurs, 4 hélices 5", batterie 3S sanglée) conforme sur les 9 contrôles. GLB relu : 93 maillages, tous fermés. Rendus f3d regardés. `tests_agi/test_engineering_composants.py` : 24 tests (chaque modèle dans son enveloppe et fermé à trois échelles, catégories et synonymes, drone multi-matières avec hélice sur l'arbre, arêtes adoucies). Les suites d'assemblage passent (89 tests) ; deux attendus mis à jour pour les coins adoucis (volume de collision mesuré sur le contour réel).

**Limites.** Catégories non couvertes rendues comme leur enveloppe. Proportions génériques par catégorie, pas le modèle exact d'une référence.

**Complément du même jour : pas réel, sens de rotation, catégorie déduite.**
- **Hélice.** Le pas fixe P ≈ 0,45 D était faux pour une petite hélice : une 5045 a P/D = 0,9. Le pas est désormais lu dans la désignation (`pas_de_designation` : « 5045 », « 10x4.7 », « 1045 », retenu seulement si le diamètre annoncé concorde avec l'enveloppe) ou dans `parametres.pas_mm`. À défaut, il suit `rapport_pas_diametre` : P/D = 0,9 jusqu'à 7 pouces, interpolé jusqu'à 0,45 à 15 pouces et au-delà. Chaque section est calée à β = atan(P / 2πr), avec un profil NACA cambré (extrados vers la poussée) maillé en loft fermé. L'ancienne enveloppe convexe de deux sections effaçait la cambrure. Quand la hauteur de l'enveloppe est trop faible, c'est la corde qui est réduite, jamais le calage. Les pales sont 3 jusqu'à 7,2 pouces, 2 au-delà (ou `parametres.nombre_pales`). Une hélice sur deux d'une couronne tourne en sens inverse (pales en miroir, couples de réaction annulés).
- **Catégorie déduite.** Quand la lecture n'a pas rempli `categorie`, `deduire_categorie` lit le vocabulaire technique du nom, de la référence puis de la fonction, toujours avec une forme compatible. « Support » et « platine » désignent la pièce porteuse et ne sont jamais pris pour le composant.
- **Nouvelles catégories.** `camera` (boîtier moulé, objectif strié vers −Y, bague, verre) et `roue` (pneu sculpté, jante à rayons, moyeu).
- **Lecture réelle du 5 décembre (Qwen 27B, commit 9db6206) : refusée après 4 tours en 26 min.** Le modèle n'a pas déclaré les trous de fixation des moteurs (« on ne perce pas un composant acheté sans trous de fixation déclarés »), l'hélice ne tenait à rien, et la batterie pénétrait un bras (placement). Deux causes corrigées à la source :
  - `motif_fixation_usuel` pose le motif de la série normalisée la plus proche de l'enveloppe, consigné comme hypothèse. Moteur sans balais : carré 9, 12, 16, 19, 25, 30 ou 35 mm le plus proche de 0,56 × Ø cloche, M2, M3 ou M4, dégagement central 0,25 × Ø. Moteur pas à pas : face NEMA 8 à 34.
  - Une hélice posée sur un moteur sans liaison reçoit l'écrou d'arbre du fabricant (liaison posée et consignée).
  - Le test `test_lecture_incomplete_du_modele_local_completee_par_le_catalogue` reproduit ces écarts et obtient un drone conforme. Le placement batterie/bras reste à la charge des tours de lecture.
- **Vérifié.** Le calage est mesuré sur le maillage à 0,75 R (écart de moins de 8° avec atan(P/2πr)), le sens inverse des hélices voisines est mesuré par la corrélation tangentielle/axiale des sommets, et chaque modèle reste dans son enveloppe à trois échelles. 33 tests dans `test_engineering_composants.py` ; 165 tests d'assemblage passent. Planche f3d regardée (hélices 5045 tripale et 1045 bipale, caméra, roue, moteur, LiPo).
- **Rejeu sans modèle des quatre tours du run réel, après correction : les quatre sont acceptés.** Le premier tour est conçu conforme sur les 9 contrôles, rendus f3d regardés. Les lectures sont sauvegardées dans `tests_agi/fixtures/lecture_libre_drone_qwen27b.json` et rejouées par `tests_agi/test_lecture_libre_drone.py`. Lois générales ajoutées, toutes consignées en hypothèse ou en décision :
  - **Normalisation tolérante de la lecture libre** (`normaliser`) :
    - côté `radial` / `rayonnant` / `en_etoile` lu comme une pièce qui rayonne sur le dessus, avec `rayon_extremite_mm` et `recouvrement_mm` repris ;
    - position sans `par_rapport_a` posée contre sa `centre_sur` ;
    - composant acheté décrit en bac retenu comme son enveloppe pleine ;
    - `dedans` une pièce pleine lu comme posé dessus (une tige garde le refus explicite) ;
    - clé `pieces` acceptée pour `entre`.
  - **Recouvrement d'une pièce rayonnante** (`placer`) : si son bout intérieur tombe au-delà du bord de la pièce centrale, la pièce est allongée vers le centre pour la recouvrir, extrémité demandée gardée.
  - **Lamage approfondi** (`_essayer_vis`) : quand aucune longueur normalisée ne correspond à la prise (support de 15 mm, filets du moteur de 4 mm : il fallait une vis entre 14,6 et 15,6 mm), le lamage s'approfondit au dixième de millimètre jusqu'à la première longueur de la série, paroi minimale sous tête gardée. Le moteur est vissé sur son support à l'établi, puis le sous-ensemble est posé sur le bras (règle existante).
  - **Place occupée** (`_degager_pieces_posees`) : un composant acheté posé librement sur une face (sans alignement, décalage ni motif), dont aucune pièce ne dépend, ne se pose pas dans une autre. La place d'une pièce fabriquée reste une décision de la lecture : sa collision revient au modèle.
    - Elle glisse puis pivote vers la place libre la plus proche en gardant 90 % de son appui ; à défaut, elle passe sur la face opposée de sa référence.
    - Tenue par une sangle, elle réserve en plus la place de la boucle à côté d'elle.
    - Sur le drone : la batterie passe sous le châssis, les bras couvrant le dessus.
  - **Sangle** : la bande libre se cherche (largeurs de la plus large à la plus étroite, sangles écartées ou rapprochées puis décalées) pour passer entre les bras.
- **Run réel n° 2 (même jour, 16 h 10, Qwen 27B, verrou GPU du banc 3D partagé) : refusé après 4 tours en 49 min.** Le dernier tour était de la prose au lieu de JSON. Le modèle a lu un **cadre en H** : quatre bras nommés à part, contre les flancs du plateau ; un support ×4 relié à chacun ; liaisons écrites `piece_1`/`piece_2` ; motif sous la clé `motif_repition`. Les trois tours JSON sont maintenant acceptés, le premier conçu conforme (rendu f3d regardé). Lois ajoutées :
  - **Pièces d'une liaison écrites une par clé** (`piece_1`, `piece_a`…) et **motif sous une clé mal orthographiée** (jamais un motif de trous de fixation), consignés.
  - **Répartition sur des homologues** (`developper_motifs`) : une pièce répétée n fois, reliée une à une à n pièces distinctes de même forme et mêmes dimensions, met un exemplaire sur chacune, posé comme la lecture l'a posé sur la première, avec une liaison par paire (avant : chaque exemplaire relié à chaque bras, 16 liaisons dont 12 sans contact).
  - **Pièce rayonnante contre un flanc** (`placer`) : sa longueur pointe vers l'extérieur (« x max » = bout libre, quel que soit le côté). Chant contre chant, rien ne s'y fixe : elle passe sur le dessus de la pièce centrale avec recouvrement, allongée pour garder son bout libre.
  - **Motif imposé d'abord** (`generer_liaisons`) : les liaisons aux trous d'un composant acheté passent avant les fixations libres, qui s'écartent de leurs perçages.
  - `repartir` accepte une région morcelée par les zones occupées.
- **Volumes balayés (10e contrôle `volumes_balayes`).** Une pièce tournante (catégorie de `TOURNANTES`, aujourd'hui l'hélice) a pour enveloppe le cylindre de révolution qu'elle balaie.
  - Ce volume, élargi du jeu radial, reste libre de toute autre pièce, hors celles de ses propres liaisons (moteur porteur, écrou d'arbre), et de tout autre volume balayé.
  - Le jeu radial vaut `jeu_rotor` = max(3 mm, R/10). C'est une règle de conception (flexion, battement, tolérance), pas une norme.
  - **Au placement** (`_jeu_des_rotors`), deux cas :
    - Disques portés par une couronne de pièces rayonnantes : les bras s'allongent vers l'extérieur jusqu'à 2 ρ sin(π/n) ≥ D + jeu. Le bout intérieur reste, la charge suit.
    - Écartement fixé par la lecture, **aucune taille fixée** : le diamètre est ramené à la plus grande taille du commerce qui laisse le jeu, si elle garde au moins la moitié du diamètre. La réduction est une hypothèse : elle est écrite comme telle dans les décisions (`hypothese`) et dans les hypothèses du graphe.
    - **Taille fixée** (`taille_imposee`) : un chiffre de la demande près du nom de la pièce (« hélices de 5 pouces », « 5045 », « Ø127 ») ou une désignation lue (nom, référence, fonction). Le diamètre est gardé (« diamètre gardé ») et l'écart chiffré revient au modèle : « la taille fixée « X » est gardée : écarte leurs supports ». Les cotes de l'enveloppe ne comptent pas : le modèle les donne toujours.
    - La demande voyage avec la lecture (`_demande`, ajoutée par `verifier_fidele` et `concevoir` avec la même clé de calcul).
  - Sinon, l'écart chiffré revient au modèle : « les volumes balayés de X et Y se recouvrent de N mm… écarte leurs supports ou réduis le diamètre ». Tests dans `tests_agi/test_volumes_balayes.py`.
  - **Taille contredite** : une taille fixée dont le diamètre annoncé (`diametres_de_taille`, à ±15 %) ne concorde pas avec `dimensions_mm` est renvoyée au modèle. Les tours 4 à 6 du run réel n° 2 écrivaient « 10x4.5 » (254 mm) pour une hélice de 100 mm : ils ne sont plus acceptés, ce que vérifie `tests_agi/test_lecture_libre_drone.py`. Le cadre en H conforme du rejeu de 87fcce9 reposait sur la réduction silencieuse à 3,5 pouces.
- **Charge au bout libre** (`_charge_au_bout_libre`). Une pièce rayonnante allongée (bras en porte-à-faux) qui ne porte qu'une pièce la porte à son bout : la pièce portée, posée sans décalage, alignement ni motif, glisse vers l'extérieur en gardant une marge de matière égale à l'épaisseur du bras ; ce qu'elle porte suit. Run réel n° 1 : supports « centrés » à mi-bras, 48 mm de bras inutile au-delà, désormais au bout. Une position chiffrée par la lecture n'est jamais déplacée. 2 tests dans `tests_agi/test_poutres_porte_a_faux.py`. Le réalisme des sections (nervures, allègements, coque) relève d'un autre chantier.
- **Boîte à charnière préparée sans modèle** (`tests_agi/test_boite_lecture_libre.py`, lectures écrites dans le style libre du modèle local : `tests_agi/fixtures/lecture_libre_boite_variantes.json`).
  - Vocabulaire des fermetures : « loquet », « fermoir », « verrou », « loqueteau », « targette », « moraillon », « grenouillère », « crochet » se lisent comme une **fermeture à loquet visible** (`loquet`, la variante gardée quand le mot la nomme) ; « fermeture invisible », « fermeture cachée », « magnétique » donnent des aimants ; « agrafe » un clip ; « gond », « paumelle », « penture » sont des charnières. La CONSIGNE et le schéma (`variante` : moraillon, grenouillere, crochet) le disent au modèle.
  - Composant plat du commerce posé contre un flanc (épaisseur ≤ 25 % des deux autres cotes) : appliqué contre la face, son épaisseur selon la normale, au lieu d'être en saillie comme une tablette.
  - Pièce de jonction (`_pieces_de_jonction`) : une pièce reliée à deux pièces qui se touchent (charnière, loquet, équerre d'angle), posée contre une face de l'une sans toucher l'autre, glisse dans le plan de cette face jusqu'à leur joint. Ni décalage ni alignement chiffrés ; un motif linéaire ne fixe que son axe.
  - Résultat : les lectures « libre » et « panneaux » sont acceptées, et la lecture libre est conçue conforme : 2 charnières à 5 nœuds, rendu f3d vu.
- **Fermeture à loquet visible** (`liaison_loquet`, `application/engineering_mates.py`). Loi générale, aucune cote propre à la boîte :
  - Repère de façade (`_Facade`) sur le joint de la pièce fixe A et de la pièce mobile B, du côté `bord`. Sans bord, ou au même bord que la charnière qui relie les mêmes pièces, `fermetures_sans_outil` le pose au bord opposé à l'axe.
  - Variante : celle que nomme la demande, sinon selon la matière (bois → moraillon, métal → grenouillère, autre → crochet), puis les autres en repli. Taille : celle du catalogue `normes.LOQUETS` la plus proche de 30 % de l'objet au droit du joint (min de la longueur du joint et des deux hauteurs de façade), les autres en repli. Chaque refus est gardé dans `tailles_ecartees`.
  - Moraillon : platine et patte à fente sur B, articulées par une broche ; piton à anse sur A, l'anse traverse la fente. Grenouillère et crochet : levier ou crochet articulé sur une chape vissée à A, qui coiffe le bec d'un crampon vissé à B. Vis à bois DIN 7997 (bois) ou ISO 10642, tête fraisée affleurante, ligament et profondeur contrôlés ; en pin de 10 mm, les moraillons de 35 et 45 mm sont refusés (aucune vis du commerce dans 10 mm de paroi).
  - Montage : platines (rang 0), organe pivotant et vis (rang 1), broche enfilée le long de l'axe (rang 2). Chaque pièce est d'un seul tenant ; les voiles d'un nœud s'arrêtent avant l'axe et en retrait de ses joues (sinon arêtes non variétés à l'export).
  - Cinématique : l'organe pivotant est tourné tous les 4° jusqu'à sa position défaite (110° moraillon, 120° levier ou crochet) contre les deux pièces, sa contrepartie, sa broche et les vis ; un contact refuse la taille. La position défaite (`Piece.pose_defaite`) est celle que `balayage_charnieres` utilise : un loquet défait qui gênerait l'ouverture est vu.
  - Rejeu des lectures (sans modèle) : lectures « libre » et « panneaux » conformes avec un moraillon de 55 mm en laiton ; grenouillère (35 mm) et crochet (40 mm) conformes quand la lecture les nomme. Rendu f3d vu : patte à nœuds autour de la broche, anse dans la fente, couvercle ouvert sans heurt. 8 tests ajoutés dans `tests_agi/test_boite_lecture_libre.py`.
  - Limite : l'animation glTF ouvre le couvercle avec la patte fermée (elle suit le couvercle) ; la patte défaite n'est pas animée.
- **Prose au lieu de JSON** (`lire_exigences`). Ollama 0.31.1 ignore `format` quand la réflexion est coupée. Une réponse sans objet ne consomme plus de tour : le modèle est relancé une fois pour l'objet seul, son explication gardée en contexte ; le journal marque `relance_json`. Test avec un modèle simulé.
- **Run réel n° 3 du drone (05/12, modèle local) : quatre bras écrits en deux paires.** Le modèle a écrit `bras_avant_gauche` ×2 et `bras_arriere_droite` ×2 (côtés « gauche »/« droite », motif polaire), et les 4 supports sur la première paire. Le moteur refusait par « motifs de tailles différentes », sans plus : le modèle a rendu la même lecture aux 4 tours. Lecture gardée en fixture (`tests_agi/fixtures/lecture_drone_run3_paires_de_bras.json`), 5 tests dans `tests_agi/test_lecture_drone_run3.py`. Lois ajoutées, aucune propre au drone :
  - **Répartition par angle** (`developper_motifs`) : un motif polaire de n exemplaires relié à plusieurs pièces répétées dont les exemplaires, réunis, sont n aux mêmes angles (à 1° près) : chaque exemplaire va sur l'exemplaire d'hôte de même angle, une liaison par paire. Sinon le refus dit les nombres et le remède (« même nombre, ou un motif dont les angles tombent sur ceux de ses hôtes »).
  - **Motif polaire contre un flanc** (`poser`) : ses exemplaires s'empilaient au même endroit ; il rayonne sur le dessus, comme le côté « radial ».
  - **Rayon intérieur** : calculé sur le plus petit écart angulaire entre toutes les pièces qui rayonnent autour du même centre (deux paires = quatre bras), plus seulement sur le motif.
  - **Centre de face réservé** (`_depart_hors_empreintes`) : une pièce rayonnante commence hors de l'empreinte (plus un jeu) des pièces centrées sur la même face sans décalage (la batterie), en gardant son extrémité et un recouvrement suffisant sur la pièce centrale. Avant, la batterie était repoussée dessous et sa sangle heurtait les bras.
  - **Motif de trous d'un composant** (`_points_motif`) : il tourne autour de l'axe du composant ; parmi les orientations qui tiennent dans la face, celle qui éloigne le plus ses trous des autres appuis de la pièce porteuse (le bras sous le support). Et un perçage dont l'anneau de matière entame un perçage déjà posé de la même pièce est un conflit dans `generer_liaisons`, la fixation se déplace.
  - Résultat sur cette lecture : seul l'écart réel revient au modèle (« 10x4.5 » = 254 mm pour 100 mm) ; avec une désignation qui concorde, conception conforme sur les 10 contrôles, rendu f3d vu (cadre en X, batterie sanglée sur le dessus entre les pieds des bras, moteurs au bout).
- **Répartition GPU trop juste** (`_couches_sur_carte`, `_interroger`). Run réel du 05/12 : carte libre (12 Go sur 16), Ollama pose 38 couches sur 66 puis se voit refuser 177 Mo de tampon de calcul, et la reprise après libération échoue à l'identique. Désormais, un manque de mémoire qui survit à la libération fait poser les couches explicitement (`num_gpu`) : mémoire libre mesurée moins 3 Go de marge (`MARGE_CALCUL_MO`), divisée par la taille d'une couche, 15 % de moins à chaque essai, trois essais au plus. 3 tests avec un serveur simulé dans `tests_agi/test_assemblage_memoire.py`.

## 2. Vue d’ensemble

Aurora est un ensemble de clients et de pipelines locaux. Le frontend React orchestre une partie des traitements ; le bridge Flask expose le système et les moteurs ; le daemon `agi_core` exécute les missions du CLI. Les chemins partagent du matériel et certains moteurs mais **ils ne sont pas encore un pipeline unique**.

```mermaid
flowchart TD
  Native[Application Tauri + React] --> IPC[Commandes Rust]
  Native --> Bridge[Bridge Flask :3001]
  Web[Navigateur local ou mobile] --> Bridge
  Web --> Vite[Vite :1420 en développement]
  Vite --> Bridge
  CLI[CLI Python aurora / jobia] --> HTTP[HTTP JSON et SSE]
  HTTP --> Bridge
  Remote[Client distant] --> Tunnel[Tunnel HTTPS]
  Tunnel --> Bridge
  Bridge --> Ollama[Ollama :11434]
  Bridge --> Comfy[ComfyUI :8188]
  Bridge --> Python[Services Python / Node / outils]
  Bridge --> Bus[Bus TCP local :3002]
  Bus --> AGI[Daemon agi_core]
  AGI --> Ollama
  AGI --> Python
  AGI --> Memory[Mémoire Chroma + SQLite]
  AGI --> Journal[Journal durable de missions SQLite]
  Bridge --> Journal
  IPC --> Ollama
  IPC --> Comfy
  IPC --> Python
  Training[auto_rl / campagnes Kaggle] --> Audits[Évaluations locales et registre]
  Audits --> Adapters[Adaptateurs explicitement validés :11435 et moteurs]
```

Le nom AGI dans le code désigne des classes et un daemon. Il ne prouve ni une intelligence générale, ni une autonomie sans limite, ni une capacité fiable d’auto-réparation. De même, les mots « validé », « expert » et les notes historiques doivent être rattachés à des critères mesurables.

### 2.1 Architecture actuelle des parcours persistants

```mermaid
flowchart LR
  Phone[Téléphone / tablette] --> Pair[Appairage et approbation sur le PC]
  Terminal[CLI local ou distant] --> Pair
  Pair --> Gate[Bridge : identité et admission]
  Native[Tauri / React natif] --> Gate
  Gate --> Queue[SQLite : missions, FIFO, baux, événements, checkpoints]
  Phone --> Control[Contrôleur de l’espace distant]
  Control --> PCBrowser[Navigateur persistant du PC :3034]
  PCBrowser --> TS[Pipelines React / TypeScript]
  Native --> TS
  TS --> Gate
  Queue --> Agent[Daemon : outils disponibles, plan, exécution, preuves, revue]
  Agent --> Dispatch[Dispatch typé 3D si demande et moteur présents]
  Dispatch --> Neural[Pipeline 3D / scènes / moteurs]
  Agent --> Other[Autres outils et services]
  Neural --> Receipt[Reçu terminal atomique et fichiers empreintés]
  Receipt --> Reconcile[Réconciliation sans rejeu du calcul]
  Reconcile --> Agent
  Agent --> Delivery[Livraison vérifiée du projet]
  Delivery --> Original[Viewer du modèle original]
  Original --> Manufacturing[Source immuable et profil imprimante]
  Manufacturing --> CAD[Conception paramétrique, pièces, BOM, essais, dossier]
  CAD --> Assembly[Viewer assemblage / éclaté / plaques]
  Assembly --> Sweep[Contrôle d’insertion continue des STL réels]
```

Le journal des missions décide de l’admission et conserve le suivi ; le navigateur PC conserve l’exécution des pipelines frontend quand le téléphone quitte la page. Le moteur 3D conserve son résultat terminal indépendamment de stdout. Ces trois persistances ont des propriétaires différents : un reçu de moteur ne termine pas automatiquement une mission, et un navigateur fermé n’est pas une preuve d’annulation du moteur.

La commande de génération 3D transmet l’objectif original au moteur disponible. Elle ne remplace pas les demandes de CAD explicite, de développement d’un viewer ou de logiciel. L’absence du script de moteur laisse la découverte et la recherche ouvertes ; elle ne déclenche pas une boucle de tentatives sur un outil absent. Les entités, formes et cinématiques proviennent de la demande, des contraintes et des données produites ; aucun projet de figurine ou de robot prédéfini n’est introduit par ces améliorations.

### 2.2 Catalogue fonctionnel transversal

| Famille | Capacités et responsabilités repérées | Sources principales / limite à vérifier |
|---|---|---|
| Dialogue | Intention, complexité, contexte, streaming, recherche, réponses vérifiées, ton, mémoire et cache | `conversationOrchestrator.ts`, `intentRouter.ts`, `realityAnalyzer.ts`, `conversationMemory.ts` ; conformité et citations nécessitent des essais sémantiques |
| Code | Objectif, plan, préflight, génération de fichiers, corrections, runners, assets, build, validation et livraison | `codeOrchestrator.ts`, familles `codePipeline*`, `codeValidation*`, `codeSandbox*`, `codeDelivery*` ; construire n’est pas prouver la demande satisfaite |
| Images | Références, synthèse et édition, workflow ComfyUI, seed, palette, galerie, métadonnées, sortie master et dérivés | `useImageViewLogic.ts`, `image_module_engine.py`, `comfyJobMonitor.ts` ; métriques d’image distinctes de la fidélité au sujet |
| Dessin | Croquis, couleurs, courbes, mise en page, interprétation et explications structurées | `useDrawingViewLogic.ts`, services `drawing*` ; structure et vérité de l’explication sont deux contrôles |
| Character Forge | Chaîne de création entre modules, admission, file, étapes, persistance des résultats et de l’issue inconnue | `characterForge.ts`, `forgeQueueStore.ts`, `projectAdmission.ts` ; reprise frontend via l’espace PC, pas rejeu aveugle d’étapes |
| 3D visuelle | Hologramme WebGL de la demande en cours (nuage reconstruit depuis les vues de référence réelles, puis GLB réel matérialisé, étapes réelles du pipeline), chronomètre et temps restant mesuré (§ 1.37), reprise transparente, références, scène multi-entités, géométrie, textures, réparation, rendus multi-vues et gates | `aurora_3d_pipeline.py`, `scene_orchestrator.py`, `mesh_acceptance_gate.py`, `threeDSubAgentsOrchestrator.ts`, `generationFx/HologramStage.tsx`, `generationFx/hologramSources.ts`, `HolographicSplatLoader.tsx` ; l’hologramme est une prévisualisation, pas une preuve de fidélité ; pas de réussite d’une scène complète avec la seule première entité |
| Fabrication 3D | Profils nommés, taille et volume utile, découpe, pièces par couleur, interfaces, fixations, plaques et export | `engineering_mesh.py`, `engineering_color_parts.py`, `engineering_connections.py` ; parois locales, jeu, résistance et imprimerie réelle restent des obligations distinctes |
| Assemblage d’ingénierie natif | Demande en français → pièces, matières, procédés, liaisons typées (vis, boulon-écrou, emmanchement, clip, charnière, colle, soudure, queue d’aronde, aimant) dimensionnées par normes, usinées sur les deux pièces, contrôles mesurés, glTF articulé et animé, vue éclatée, dossier | `engineering_standards.py`, `engineering_assembly*.py`, `engineering_mates.py`, `engineering_requirements.py`, `/api/3d/assembly`, aiguillage `conception` du pipeline 3D (§ 1.41) ; capacités estimées, aucune résistance certifiée |
| Conception d’ingénierie | Objectif libre et composants imposés, division en 5 sous-agents CAO/cinématique avec télémétrie STL temps réel (`sample_points_mm`), métrologie complète (`assembly_precision` : masse, surface, centre de gravité, stabilité statique, jeux d’interface), CAD reproductible, STL, placements, BOM, sources, tests, dossier MD/HTML/PDF imprimable et ZIP | `engineering_design_api.py`, `engineering_project.py`, `EngineeringDesignPanel.tsx`, `threeDSubAgentsOrchestrator.ts` ; hypothèses, enveloppes supposées et blockers visibles, aucune certification automatique |
| Assemblage et mouvement | Vue originale séparée, assemblé, éclaté 3D radial/cinématique ou linéaire avec lignes guides, coupe transversale X/Y/Z temps réel, centre de gravité 3D, plaques, coordonnées, liaisons simples/composées, fermeture numérique et collisions (avec cache LRU des maillages) | `project_viewer.html`, `engineering_viewer.html`, `engineering_motion.py` ; mouvements fonctionnels échantillonnés, insertion droite contrôlée continûment sous les limites déclarées |
| Voix | Microphone, transcription, nettoyage, synthèse, prononciation, lecture et lipsync | `voice_service.py`, `VoiceCopilotView.tsx` ; permissions HTTPS, latence et intelligibilité à mesurer séparément |
| Academy / Learning | Recherche, ressources, cours, quiz, explications, vérifications numériques, symboliques et formelles (SymPy + solveur SMT Z3 via `scientific_oracle.py`), recherche de contre-exemples et évaluation sémantique | services `learning/`, `learningResearch.ts`, `learningSemanticEval.ts`, `scientific_oracle.py` ; un oracle formel prouve ou réfute les relations algébriques/SMT mais ne garantit pas la résolution des problèmes ouverts indécidables |
| Simulation | Scènes, import/export, états, contraintes et pas physiques reproductibles | services `simulator/` ; distinguer rendu, cinématique, dynamique et matériel mesuré |
| Cyber | Analyse dynamique par premiers principes, extraction AST/CFG et résolution de contraintes SMT Z3 (`scientific_oracle.py --mode cyber`, `symbolicExecutionEngine.ts`, `dynamicZeroDayEngine.ts`), remédiation en boucle fermée (`closedLoopPatchEngine.ts`) et opérations sous permissions | `services/cyber/`, `scientific_oracle.py`, `SymbolicExecutionLab.tsx`, `DynamicZeroDayLab.tsx` ; cible et autorisation attachées à l’exécution |
| Cowork / recherche | Fichiers, extraction documentaire, contexte projet, planification, dépendances, recherche web, navigation et actions | `coworkOrchestrator.ts`, services `cowork*`, routes Cowork/recherche/actions ; connecteur déclaré distinct d’un connecteur utilisé et vérifié |
| Agents, skills, MCP | 21 rôles officiels orientés boucle scientifique (recherche, hypothèse réfutable, test discriminant, capitalisation de skills via `create_skill`), parité `aurora-remote-cli` (`test_hypothesis`, `create_skill`, `search_web`, `fetch_url`), découverte d’outils et délégation bornée | `agent_registry.py`, `agi_core/context.py`, `mission_agent.py`, `mission_protocol.py`, `local_mission.py` ; skills de développement, profils UI et agents runtime distincts |
| Missions et reprise | Demande immuable, plan, critères, preuves, baux, événements, reprise, diagnostic de stagnation par hypothèse discriminante (`mission_recovery.py`), file et estimation mesurée | `mission_store.py`, `mission_recovery.py`, `runtime_policy.py` ; effets externes inconnus conservés, pas de garantie exactement une fois sur tout shell |
| Accès et mobilité | Appairage PC/téléphone/CLI, validation sur le PC, tunnel, découverte GitHub, reconnexion et espace PC | `device_pairing.py`, `persistent_workspace.py`, `persistent-workspace.mjs`, CLI transport ; URL présente distincte d’une disponibilité du moteur |
| Livraison et visualisation | Artefacts confinés au projet, hash, ZIP, sources, viewer tactile, modes séparés, reprise des résultats | `cli_artifacts.py`, `projects_api.py`, `engineering_project.py` ; octets téléchargés et inspection sémantique sont deux preuves |
| Modèles et ressources | Inventaire, options réellement appliquées, contexte mesuré, ajustement borné, mémoire, modèle/adapter audité et inférence | `llm_gateway.py`, `runtime_policy.py`, `auto_rl/`, registres ; choisir par qualité et budget observés, pas par la seule taille du modèle |
| Entraînement / évaluation | Préférences, campagnes, audits, corpus, seeds, registre, adaptateurs et contrôle d’intégration | `auto_rl/`, `kaggle_sync/` ; aucune campagne coûteuse ni remplacement de poids lancé par cet audit |
| Exploitation multi-OS | Lanceurs, services, readiness, empreintes de builds, santé, diagnostics, logs, conventions de chemins et publication d’état | `start-aurora.sh`, `scripts/launch_runtime.py`, scripts tunnel/live, CLI ; CI Windows/macOS distincte d’un essai physique du popup natif sur ces OS |
| Variantes historiques | Identifiants Vidéo/Manga, anciens skins et extensions peuvent subsister dans types, imports ou moteurs | vérifier `types/app.ts`, navigation, graphe d’imports et services avant suppression ; présence du type `video` ne prouve pas une vue active |

Les paramètres, routes et commandes individuelles sont indexés dans le catalogue mécanique et les sections 7–19. Cette table est l’index fonctionnel : les sources citées sous `services/`, `hooks/` ou `views/` sont dans `application/src/`, les moteurs dans `application/python-services/`, sauf chemin complet indiqué. Les composants actuellement déclarés dans `ModuleId` comprennent conversation, image, code, video, drawing, 3d, learning, voice et cyber ; Cowork/Forge/ingénierie sont aussi des parcours et overlays. L’union de types n’est pas le menu de navigation.

<a id="composants"></a>
## 3. Composants, processus et données

| Composant | Entrée et responsabilité | Dépendances et sortie |
|---|---|---|
| Frontend | `application/src/main.tsx`, `App.tsx` ; navigation, skins, stores, interactions, orchestration TypeScript | React 19, Zustand, Three.js, API du bridge ou IPC Tauri |
| Natif | `application/src-tauri/src/` ; commandes Rust et accès hôte | Tauri v2, Tokio, reqwest ; bundle `application/dist` intégré au binaire |
| Bridge | `application/bridge_server.py` ; Flask, proxy, ressources, enregistrement des blueprints | Python applicatif ; HTTP 3001, services et fichiers locaux |
| Blueprints | `application/routes/*_routes.py` | CLI, voix, FS, Python, médias, matériel, recherche, connecteurs |
| Moteurs Python | `application/python-services/` | FLUX/ComfyUI, 3D, Blender, STT/TTS, extraction, évaluations et utilitaires |
| Missions | `aurora_agi_daemon.py`, `agi_core/` | Bus TCP 3002, Ollama, sous-processus, mémoire Chroma |
| CLI | `../aurora-remote-cli/aurora_cli/cli.py` | Click, Rich, prompt_toolkit, httpx ; JSON/SSE vers le bridge |
| Wrapper local CLI | `aurora_cli.py` | Importe le dépôt CLI voisin ; impose le bridge local 3001 |
| Découverte distante | `../aurora-live/tunnel.txt` | Adresse du tunnel publiée ; README d’état généré |
| Entraînement | `auto_rl/`, `cycle_app.py`, `kaggle_sync/` | Jeux de préférences, calcul distant borné, audits locaux, adaptateurs |
| Extensions | `application/extension/`, `application/aurora-connect-extension/`, `extension_chrome/` | Connecteur navigateur et interfaces de pont ; certaines variantes sont historiques |

### 3.1 Ports et supervision

| Port | Rôle dans le code | Exploitation constatée / prudence |
|---|---|---|
| 3001 | Bridge Flask | Service utilisateur `aurora-bridge` ; écoute `0.0.0.0` dans le point d’entrée |
| 3002 | IPC pub/sub du daemon | Écoute localhost ; requis par les missions, absent lors du relevé |
| 1420 | Vite dev UI | Lancé par `npm run dev:web` ou le lanceur ; absent lors du relevé |
| 8188 | ComfyUI | `aurora-comfyui`, localhost, Python de son venv |
| 11434 | Ollama | Service système `ollama` ; modèles locaux |
| 11435 | Inférence des modèles audités | `aurora-trained-models` lance `python -m auto_rl.serve` |
| 3009 | Viewer HTTP de fichiers | `aurora-viewer` ; ne remplace pas les viewers propriétaires servis par le bridge ni le bus |
| 3034 | Espace navigateur persistant du PC | `aurora-workspace` ; protocole interne authentifié, contrôleur téléphone via le bridge |

`start-aurora.sh` et les unités systemd constituent deux mécanismes de lancement. Le script peut tenter de relancer des services déjà présents. Ses variables d’environnement n’affectent pas rétroactivement le processus Ollama lancé par systemd. Une supervision unique avec dépendances, readiness et versions observables est une amélioration prioritaire.

### 3.3 Variante serveur cloud et intégrations navigateur/mobile

`application/cloud/cloud_bridge.py` et `application/cloud/start.sh` constituent une variante de déploiement distincte du bridge local. `bootstrap_runpod_a100.sh` prépare un environnement de GPU distant ; les exigences Python associées sont dans `application/cloud/requirements.txt`. `scripts/start-cloud.mjs` démarre Vite avec `VITE_CLOUD_MODE=true` et une URL de bridge : cette commande seule ne provisionne pas un GPU ni tous les moteurs.

Ne pas assimiler l’ouverture de l’interface locale par tunnel à un déploiement RunPod. Le premier utilise le PC ; le second déplace les processus et le stockage. Les tarifs, disponibilités, sessions et modèles de l’ancien `CLOUD_DEPLOY.md` sont historiques, pas des recommandations actuelles. Aucun déploiement cloud n’a été testé dans cette consolidation. La compatibilité des deux bridges doit faire partie de la matrice de contrats.

`application/extension/` est identifié comme source canonique par le manifeste de `extension_chrome/`, qui conserve un fallback obsolète. `application/aurora-connect-extension/` contient une autre variante Manifest V3 avec service worker, scripts de contenu et accès aux onglets. Identifier l’extension effectivement installée avant de modifier un connecteur. Les permissions `<all_urls>`, l’origine de connexion et les données extraites demandent un contrôle explicite.

Les anciens plans Pronote/ENT décrivent collecte du DOM, authentification utilisateur, extraction structurée et rapprochement avec Academy. Une proposition dans ces plans ne prouve pas son implémentation. Les parcours d’extraction réels sont à rapprocher de `cowork_ext_bp_routes.py` et de l’extension chargée. Le mobile React, `application/mobile/` et `application/aurora-mobile-bridge/` sont également des surfaces différentes ; ne pas attribuer leurs capacités à une seule application mobile universelle.

### 3.2 Données et frontières

| Données | Emplacement / propriétaire | Règle |
|---|---|---|
| Sorties applicatives | `application/output/<module>/<projet>/...` | Contrat de `python-services/aurora_output_paths.py`, façade `sortie_module()` |
| Livraisons distantes | `<workspace>/.transfer_to_client/<mission_id>/` | Artefacts à vérifier et à télécharger ; une présence serveur ne prouve pas une livraison client |
| Sessions et états CLI serveur | `$XDG_DATA_HOME/aurora/`, par défaut `~/.local/share/aurora/` | JSON : sessions, agents dynamiques, états, connexions ; données privées |
| Configuration CLI client | Résolue par `aurora_cli/core/paths.py` et `config.py` | XDG / conventions de l’OS ; ancienne configuration `~/.aurora` migrée si nécessaire |
| Mémoire des missions | `db_vector/`, Chroma | Ancien `db_vector` conservé s’il existe ; surcharge `AURORA_MEMORY_DIR`, puis répertoire de données utilisateur |
| Conversations et UI | Stores Zustand, stockage navigateur, IndexedDB pour certains blobs | Une origine localhost et une origine de tunnel n’ont pas le même stockage navigateur |
| Modèles | `modele/`, caches Hugging Face, Ollama utilisateur et système, `~/.local/share/auroraia/` | Ne pas confondre cache de modèles et cache jetable |
| Environnements | `.venv`, ComfyUI/venv, Conda, outils locaux | À préserver avec leurs versions ; absence d’un paquet dans un venv ne prouve pas son absence partout |
| Secrets | `.secrets/`, clés d’extension, config CLI, connexions, variables d’environnement | Ne jamais copier les valeurs dans ce maître, les logs ou une archive publique |

<a id="parite"></a>
## 4. Application standard, web distant et CLI

| Fonction | Natif / interface standard | Navigateur / tunnel | CLI |
|---|---|---|---|
| Navigation et rendu | React, skins, Tauri | Même frontend si le bundle servi correspond | Interface terminal séparée |
| Accès hôte | Commandes Rust + HTTP local | HTTP du bridge, chemins d’assets accessibles à distance | Outils et fichiers côté serveur, puis transfert explicite |
| Conversation | `conversationOrchestrator.ts` : intention, recherche, génération, vérification selon le parcours | Même orchestration frontend sous réserve des transports et capacités navigateur | `chat_stream` ou mission autonome ; ne pas supposer une équivalence au pipeline UI |
| Code | `codeOrchestrator.ts`, sandbox, corrections et critères de livraison | Même pipeline ou runners Node via bridge selon l’entrée | Boucle de mission `agi_core`, outils, contrôles explicites et revue LLM de conclusion |
| Image | `useImageViewLogic.ts`, workflows FLUX, références, retouches | API/ComfyUI via bridge, reprise partielle des états | Outil `generate_image` et moteur Python ; contrat différent de la galerie UI |
| 3D | Planification TS, pipeline Python, viewer Three.js | Assets propriétaires, source séparée des assemblages, espace PC persistant | Dispatch `generate_3d` vers le pipeline local pour demandes visuelles explicites ; CAD et ingénierie restent des parcours distincts, sans parité automatique de toutes les étapes UI |
| Voix | Microphone, rendu, overlay, STT/TTS | Permissions navigateur, HTTPS et transport requis | Capacités disponibles par outils ; pas une réplique de l’overlay vocal |
| Progression | Événements frontend, polling, streams | Contrôle du workspace PC ; transport adapté au tunnel | Événements durables avec curseur, SSE local ou suivi JSON distant ; progression réelle des moteurs conservée après saturation des logs |
| Arrêt / reprise | AbortController et contrats propres aux moteurs | Déconnexion réseau distincte d’une annulation | Demande d’arrêt via bridge et bus ; journal SQLite, checkpoint et reprise explicite du même objectif |
| MCP et navigateur | Runtime navigateur commun et outils du daemon ; parité de tous les contrôleurs React non établie | Même runtime via API authentifiée ; le trajet tunnel réel reste à tester | CLI distant : catalogues, ressources, prompts, appels et fermeture ; CLI local : sessions stdio persistantes ; pas encore de Streamable HTTP/OAuth |
| Preuves JSON externes | Daemon : `json_evidence` compare aux reçus retenus | Pas de garantie générale sur les vérificateurs frontend | Daemon distant ou `verify_json_evidence` local ; liaisons explicites, sans certificat de vérité ni de couverture complète |
| Modèle par défaut | Config TypeScript et sélection adaptative | Config frontend + réalité des modèles serveur | `_ext_default_model()` et `LLMGateway` peuvent choisir un autre modèle |
| Connexion | Accès local et approbation des appareils sur le PC | Appairage et session d’appareil ; protection à vérifier route par route | Appairage PC puis Bearer délivré au client ; pas de clé à copier manuellement dans le parcours normal |

**Conclusion d’architecture :** même machine et mêmes poids ne signifient pas même chemin logiciel, mêmes paramètres, mêmes garanties ou même résultat. L’objectif d’amélioration est un contrat partagé et une parité mesurée, pas une simple égalité de noms dans les menus.

<a id="priorites"></a>
## 5. Constats et priorités d’amélioration

### Fiabilité des diagnostics et du suivi 3D

Le rapport du classement des sources de mouvement sépare la tenue mécanique de la fidélité à la demande avec `phrase_verifiee`. Le rejeu des données existantes sur le PC maître place `motionstreamer_segments_ik` en tête avec `phrase_verifiee=false`. Le GLB correspondant conserve les gestes du BVH selon les 22 os appariés et son déplacement horizontal net est de 0,162 fois la taille, contre 2,328 pour le clip antérieur. Les vues `f3d` montrent un salut et ne suffisent pas à confirmer la garde finale. Ce champ appartient au rapport de sélection en CLI directe. Sa propagation vers le natif, le web/tunnel et le CLI de missions reste à vérifier.

Pour le même maillage fin, le transfert des huit pièces PartCrafter avec correction des îlots donne 1,98 % de paires frontières et un maximum de 1 958 composantes par pièce en 75,9 s, contre 2,87 %, 3 322 et 70,1 s à cinq pièces. Les vues `f3d` de face et de dos préservent mieux la cape comme région distincte, avec une tache au dos et une chevelure encore divisée. Le p95 pièce vers maillage fin augmente de 0,02135 à 0,03653, en fraction de la diagonale. Le nombre de pièces ne constitue donc pas à lui seul une règle de qualité. Rapport et vues dans `~/aurora-3d-islands-check/application/output/topologie-ilots-n08/` sur le PC maître.

Les cinq sorties PartCrafter `n05` ont aussi été rendues séparément avec `f3d` (`apercus/source-piece_00.png` à `source-piece_04.png` dans le même essai). La pièce 01 porte l'essentiel de la chevelure, tandis que les pièces 02 et 04 contiennent chacune de grandes surfaces du vêtement dans des régions similaires. Les pièces 00 et 03 contiennent de petits éléments dispersés. C'est une observation visuelle du découpage source. Elle motive une comparaison des autres tirages avant d'ajouter une nouvelle pénalité au transfert.

Le contrôle `f3d` du `scene_coloree.glb` PartCrafter à cinq pièces, avant recalage ni étiquetage TRELLIS.2, montre déjà des plages de plusieurs couleurs sur la cape et à la transition cheveux-dos. Le transfert ne peut donc pas être tenu pour seule cause. L'essai concerne cette génération et ne départage pas à lui seul une mauvaise segmentation de volumes superposés. Vues `source-face.png`, `source-dos.png` et `source-profil.png` dans le dossier `apercus` de `topologie-ilots` sur le PC maître.

La correction des faces isolées par voisinage unanime a réattribué 694 faces sur 585 995 dans le même rejeu. Le maximum de composantes passe de 3 713 à 3 322 et la part des paires frontières de 3,10 % à 2,87 %, pour un temps total observé de 70,1 s contre 69,3 s. Les vues `f3d` restent visiblement mélangées aux grandes frontières. Ce résultat valide une réduction locale des îlots, et la fidélité de la séparation reste à établir. Rapport et vues sur le PC dans `~/aurora-3d-islands-check/application/output/topologie-ilots/`.

Sur les mêmes fichiers, la pénalité multiplicative par désalignement des plans tangents a donné 6 087 composantes pour la pièce la plus fragmentée et 5,26 % de paires frontières en 69,8 s, contre 3 713 et 3,10 % en 69,3 s pour les distances seules à trois points. Les trois vues `f3d` montrent encore le mélange des régions. Ce candidat est écarté pour la livraison. Les preuves de cet essai restent sur le PC dans `~/aurora-3d-tangent-check/application/output/topologie-tangentes/`.

**Génération par pièces, essai de composant sur le PC maître.** La soudure utilisée pour mesurer la connectivité conserve les indices des faces sources pour l’étiquetage. Sur le GLB du banc du 28 novembre et les cinq pièces PartCrafter, l’attribution candidate par moyenne de trois distances dans chaque triangle, comparée au seul centre avec la même soudure, réduit le maximum de composantes de 4 242 à 3 713 et les paires frontières de 3,46 % à 3,10 %. Le temps total observé passe de 64,9 à 69,3 s. Les vues `f3d` appariées de face, dos et profil montrent encore un mélange entre cape, cheveux et corps. L’essai porte sur le producteur Python en CLI directe. L’adoption dans le natif, le web/tunnel et le CLI de missions reste à vérifier avec une séparation sémantique correcte. Aucun seuil du juge n’est étalonné par cet essai.

`/api/services/status` conserve ses trois indicateurs et exige désormais une réponse HTTP 2xx de chaque moteur. Une redirection, un refus explicite et un délai dépassé donnent un état indisponible pour le moteur concerné. Le test du contrat utilise le blueprint Flask et substitue les deux réponses amont. La sonde indique l’accessibilité HTTP, et la capacité de produire un résultat relève d’un essai distinct.

L’événement 3D `juge` appartient aux étapes de contrôle journalisées. Il ne déplace pas la phase de génération et le verdict de livraison conserve son traitement terminal. Le test de synchronisation vérifie le classement de cet événement sans lancer de génération.

Le lot associé dans `aurora-remote-cli` transmet les références explicites au runtime local, y compris après repli avant admission distante. L’archive locale attache le chemin relatif, la taille et le SHA-256 de chaque référence dans le workspace et refuse une reprise si ces preuves changent. Les transferts et sauvegardes de révision sont sérialisés par fichier, et l’appairage sauvegarde l’adresse et le jeton ensemble. `jobia doctor --share` produit un diagnostic JSON versionné limité aux métadonnées partageables, hors ligne par défaut. L’installeur du renderer retente le téléchargement lorsqu’un cache appartient à une autre version et conserve le binaire précédent tant que le remplaçant n’a pas passé sa vérification.

Après une interruption de téléchargement, le client calcule l’empreinte sur le fichier partiel complet avant de remplacer la destination. Le test simule une réponse initiale HTTP 200 interrompue, puis une reprise HTTP 206 à la position exacte avec `Range` et `If-Range`.

`jobia mission "demande" --plan` produit le contrat JSON `jobia.mission-preview.v1` avant admission. Il décrit les voies possibles, le trajet et la taille des références, les permissions demandées, le budget de contexte demandé et le dossier client. En mode automatique, la disponibilité du bridge reste à observer au lancement. Le test interdit l’ouverture du bridge et vérifie l’absence de checkpoint ou d’historique créé par cet aperçu.

`jobia missions export-evidence ID LIVRABLE_JSON CONTRAT_JSON` écrit sur stdout un dossier `jobia.json-evidence-bundle.v1` avec les octets UTF-8 du livrable, les reçus complets explicitement cités dans `bindings` et les éventuelles `expressions`. Le parcours local lit le checkpoint et le parcours distant utilise les reçus retenus du bridge. `jobia missions verify-evidence DOSSIER [--artifact LIVRABLE_JSON]` recalcule les empreintes et les correspondances hors ligne, et contrôle avec cette option les octets d'un fichier externe. La taille du dossier est bornée. Les preuves exportées peuvent contenir des données de mission. Les empreintes détectent une modification et la vérification ne fournit ni signature du producteur ni preuve de vérité externe. Ce contrat concerne les livrables JSON.

`jobia verify-3d MODELE.glb --export-proof DOSSIER` exporte les preuves enregistrées d'un GLB attribué à un checkpoint JOBIA valide. Le dossier réunit les références, les vues, la planche et le rapport, avec des chemins relatifs et des empreintes contrôlées après copie. `jobia verify-3d MODELE.glb --proof DOSSIER` vérifie hors ligne le fichier original et le dossier, même déplacés ou renommés. L'export ne produit pas de nouveau GLB. Il reste lié à la version du contrat visuel et porte sur les observations enregistrées. Le test utilise des fixtures, vérifie le déplacement du dossier et rejette une vue modifiée.

`jobia missions compare-evidence LOCAL_JSON DISTANT_JSON` revérifie deux dossiers de preuves appariés explicitement et compare les champs couverts, les relations déclarées, les expressions, les valeurs JSON et les octets d'origine. Le rapport indique les chemins JSON vérifiés qui divergent, sans recopier leurs valeurs. Une divergence de contenu ou de couverture donne un code non nul. La comparaison ne déclenche aucune mission et ne permet pas de déduire le temps d'exécution, l'identité du moteur ou l'équivalence des requêtes et des modèles.

Les travaux ci-dessous sont des **propositions**, pas des correctifs exécutés par cette consolidation. Les priorités reflètent l’impact ; elles ne constituent pas une note de qualité globale.

| ID | Priorité | Constat et preuve locale | Amélioration et critère d’acceptation |
|---|---|---|---|
| A01 | P0 | Suivi JSON durable dans `aurora_cli/bridge.py` pour les Quick Tunnels ; mission et livraison publiques observées en sections 1.18–1.19 | Maintenir la reprise par curseur et tester les autres transports ; ne pas attribuer à un Quick Tunnel le support SSE ni une disponibilité permanente |
| A02 | P0 | Historique : le diagnostic annonçait SSE sans flux réel ; désormais son état est `unverified` et la readiness mission exige une réponse IPC avec abonnement `mission.start` | Distinguer liveness, readiness et test fonctionnel ; vérifier daemon, abonnement IPC et événement de test non destructif ; rendre un statut dégradé et un code retour exploitable |
| A03 | P0 | Contrôle direct des outils ajouté : SAFE bloque écritures/commandes, sous-agents bornés par les permissions du parent ; le shell de l’hôte reste sans sandbox OS | Centraliser l’autorisation au point d’exécution, y compris sous-agents ; tests négatifs SAFE/STANDARD et frontières de workspace ; aucun contournement par shell |
| A04 | P0 | Plusieurs API non-CLI exposent fichiers, commandes ou moteurs ; présence d’un décorateur seule insuffisante pour juger la couverture | Matrice routes × authentification × capacité × origine ; refus vérifié des appels non autorisés, contrôle CORS et exposition du bridge ; ne pas ouvrir un tunnel en assimilant URL difficile à deviner et protection |
| A05 | P0 | Corrigé pour le journal des missions : SQLite, clés d'idempotence, événements et checkpoints, curseurs persistants et baux | Étendre la reprise propre à chaque moteur ; ne pas confondre le journal et une garantie exactement une fois pour les commandes externes ; valider aussi le tunnel réel |
| A06 | P1 | UI Code : `qwen3-coder:30b` ; CLI/AGI : priorité à `qwen3-coder-next:q4_K_M` | Un registre commun des modèles et profils, overrides explicites par mission ; mêmes prompt/seed/paramètres comparés entre clients et différence documentée |
| A07 | P1 | Missions : skills découverts puis lus explicitement ; MCP stdio persistant, ressources/prompts et navigateur réellement appelés via le CLI (sections 1.28–1.30) | Vérifier la sélection pertinente et la mission entière ; catalogue, reçu et qualité de livraison sont des preuves distinctes ; Streamable HTTP/OAuth et parité UI complète restent à développer |
| A08 | P1 | Réutilisation et attente des services, conservation du tunnel et verrou de lancement corrigés ; relance réelle sans changement de PID/URL en section 1.19 | Poursuivre l'unification de la supervision ; les variables exportées par un script ne reconfigurent pas un Ollama système déjà actif |
| A09 | P1 | Réservation mémoire entre vision, FLUX, 3D et LLM distribuée entre composants | Ordonnanceur GPU commun avec budget mesuré, file et annulation ; corpus à qualité constante, RAM/VRAM/swap et latence médiane/p95 publiés |
| A10 | P1 | Pipelines Image/Code/3D différents entre UI et CLI | Contrat `job/artefact/erreur` commun ; corpus identique par transport, récupération vérifiée et reprise sans produire à nouveau un artefact accepté |
| A11 | P1 | Registre runtime applicatif `application/agent_registry.py` (21 rôles couvrant les 18 modules), distinct des exports des agents de développement ; tracker historique à réconcilier | Registre unique agents → hiérarchie → API → affichage ; validateur sans écart ; conserver les rôles existants lors de la migration |
| A12 | P1 | Empreintes de sources et d'artefacts vérifiées par `scripts/launch_runtime.py` ; reconstruction et erreurs du lanceur corrigées en section 1.19 | Rendre l'identité du build effectivement chargé observable sur chaque surface ; un binaire déjà ouvert ne recharge pas automatiquement son nouveau fichier |
| A13 | P1 | CLI `main` harmonisé à Python ≥ 3.10, conventions de chemins par OS et environnement client distinct ; seul Linux/Python 3.12 est exécuté ici | Version supportée explicite, environnements reproductibles, dépendances du CLI séparées des moteurs ; installation neuve et diagnostics sur les OS pris en charge |
| A14 | P1 | Évaluation Image/3D parfois limitée à structure, netteté, métriques ou anciennes notes | Corpus sémantique annoté : sujet, quantités, relations, texte, identité ; distinguer validité technique, conformité et qualité visuelle |
| A15 | P2 | Couplage `routes/*` → `bridge_server`, regroupements très volumineux | Extraire services de domaine et schémas, puis factory d’application testable ; tests de contrat conservant les API existantes |
| A16 | P2 | Variantes UI et scripts historiques nombreux | Graphe d’imports + couverture d’usage avant suppression ; partager logique métier, garder différences visuelles intentionnelles ; ne pas déduire « inutilisé » du seul nom V1/V3 |
| A17 | P2 | Modèle documentaire ancien fragmenté et majoritairement ignoré par Git | Deux sources éditables : ce maître et AGENTS ; exports contrôlés, empreintes de code, revue de fraîcheur ; historique dans archive vérifiée |
| A18 | P1 | Boucle professeur (section 1.36) exécutée sur deux élèves de 7 milliards de paramètres ; le modèle principal `orcarouter/Qwen3.8-27B-Uncensored` (accès restreint) et les modèles de 30 milliards et plus n’ont passé ni diagnostic ni entraînement ; la famille Qwen3.5 du modèle principal est éprouvée de bout en bout sur l’élève de répétition `qwen3.5:0.8b` | Diagnostic puis cycle sur une machine d’au moins 24 Go de VRAM avec le jeton du propriétaire ; même règle de verdict pré-enregistrée ; parcours natif, web/tunnel et CLI couverts ensemble puisque tous appellent le même tag Ollama |
| A19 | P1 | Étape Ollama de la boucle professeur (création du modèle, examen tel que servi, bascule du tag) seulement simulée le 12 novembre : binaire non installable dans la session, PC non joignable | Exécuter `python -m auto_rl.professor.install deliver` sur le PC, consigner le verdict de déploiement, vérifier `rollback` ; ne déclarer un modèle renforcé « utilisé par défaut » qu’après cette observation |
| A20 | P2 | Les moteurs non textuels (image, 3D, vidéo, voix) n’ont pas d’examen apparié équivalent ; la boucle professeur ne les entraîne pas | Corpus et corrigés déterministes par moteur (voir A14) avant tout entraînement ; ne pas transposer les scores de la boucle texte |
| A21 | P2 | Le tag `qwen2.5:7b` produit aussi des JSON stricts hors de ses modules déclarés (profil de marque de la recherche web, scène de l’architecte Hunyuan, repli de la route vocale) ; la tranche de la boucle professeur ne les examine pas, seul un contrôle de 60 questions Cowork dans le format servi a été fait (56,7 % → 58,3 %, aucune réponse cassée) | Déclarer Cowork parmi les modules du tag dans `auto_rl/professor/students.py` au prochain cycle, pour que l’examinateur l’examine et que l’installeur l’exige ; parcours natif, web/tunnel et CLI couverts ensemble puisque tous appellent le même tag |

**Preuve externe pour A01 :** Cloudflare documente l’absence de prise en charge de SSE par les Quick Tunnels. C’est une incompatibilité annoncée avec le transport utilisé par le CLI ; cela ne prouve pas à lui seul l’origine de tous les incidents passés. La migration doit être testée sur le vrai trajet distant. [Cloudflare — Quick Tunnels](https://developers.cloudflare.com/cloudflare-one/networks/connectors/cloudflare-tunnel/do-more-with-tunnels/trycloudflare/) (consulté le 24/09/2026).

### Plan de réalisation proposé

1. Rendre les diagnostics fiables, observer daemon/bus et tester le transport externe.
2. Définir les contrats de mission, permissions, événement, annulation et livraison ; couvrir les erreurs avant unifier les implémentations.
3. Aligner modèles, profils mémoire et chemins de génération entre interface et CLI.
4. Mesurer la qualité réelle avec un corpus commun ; optimiser après attribution du temps à la file, au chargement, à l’inférence et au transfert.
5. Consolider supervision, build, stockage et observabilité ; supprimer seulement les branches réellement remplacées et testées.

### 5.1 Choix d’architecture réalisés le 13 octobre et alternatives comparées

« Meilleure solution » signifie ici le choix retenu pour un PC local, une file GPU, une utilisation gratuite sans service supplémentaire, des clients intermittents et des résultats vérifiables. Ce n’est pas une supériorité universelle ni un benchmark contre tous les produits. L’ordre des critères est : préserver la demande et les données, éviter le faux succès et le rejeu inconnu, produire une preuve, borner le coût, puis optimiser la latence.

| Problème mesuré | Alternatives pertinentes | Choix développé et raison | Compromis / critère de validation |
|---|---|---|---|
| Fin de génération perdue après déconnexion, délai ou perte de stdout | Relancer automatiquement ; rester bloqué indéfiniment ; ajouter un orchestrateur distribué ; réconcilier un reçu terminal | Reçu atomique indépendant du transport et réconciliation par demande, ID, version du producteur et hashes des artefacts. Il conserve le calcul fini et évite une nouvelle génération sans installer un broker | Hashing et petit fichier supplémentaires ; pas d’attestation signée ni de preuve sémantique. Crash de remplacement, mauvais ID, fichiers altérés et issue négative testés ; zéro appel au moteur lors d’une reprise valide |
| Modèle 3D disponible ou absent selon le déploiement | Forcer le même outil sur toute machine ; laisser le LLM inventer un nom ; basculer selon la présence réelle | Dispatch typé seulement si le script existe, le plan est accepté et la demande est une génération visuelle explicite. Sinon découverte normale | Présence du script distincte de sa readiness CUDA. Test d’environnement sans moteur et stagnation de recherche conservé |
| Collision entre deux positions libres | Tester seulement les extrémités ; diminuer arbitrairement le pas ; collision continue exacte généralisée ; enveloppe conservatrice | Enveloppe convexe de la pièce aux deux extrémités d’une translation. Elle contient tout le volume balayé : disjointe, elle permet un verdict continu dans ce modèle ; si la pièce est concave et l’enveloppe intersecte, verdict indéterminé | Pas de rotation, de déformation ni de jeu certifié. Plus conservateur qu’un solveur exact de solides concaves. Contre-exemple réel de paroi 0,01 mm détecté malgré deux extrémités libres ; faux refus de concavité évité |
| Choisir une insertion sans emplacement ou mouvement prédéfini | Une direction fixe ; quelques poses animées ; recherche géométrique de candidats | Axes et normales dominantes des faces réelles, comparaison bornée et trajet confirmé le plus court parmi les directions testées | Jusqu’à 12 directions, pas d’optimum global ni de preuve qu’un trajet tournant est impossible. Hashes, matrices, couverture des lots et critère de sélection conservés |
| Précision perdue pour des placements éloignés | Calcul mondial float32 ; recentrage seul ; précision double avec repère local et statuts contrôlés | Recentrage numérique sans modifier le CAD, entrée Manifold64, refus des erreurs et du dépassement de précision. Le contrôle garde les hashes et placements originaux | Contre-exemple mesuré : une paroi de 0,01 mm à un décalage de 400 000 000 mm donnait 0 mm³ avec la conversion float32 mondiale ; le nouveau calcul retrouve environ 0,01 mm³ comme près de l’origine. Ce n’est pas une mesure de précision d’imprimante |
| Catalogue documentaire périmé | Copier des listes à la main ; remplacer aveuglément les anciens hashes ; catalogue versionné issu de Git | Catalogue des sources indexées et des déclarations littérales, détectant ajouts/suppressions/changements ; historique de septembre conservé | N’exécute pas les services et exclut les brouillons. Déclarations dynamiques et politiques restent à lire/tester ; tests prouvent absence d’imports et exclusion de poids/brouillons |
| Nouveau modèle plus volumineux envisagé alors que le parcours échoue | Augmenter les poids en espérant corriger l’orchestration ; corriger le contrat et mesurer le modèle ensuite | Correction de la cause observable : faux besoin d’animation, outil réellement disponible, conservation du résultat et contrôles géométriques | Aucun gain universel de qualité sémantique annoncé ; remplacer un modèle demande un corpus comparatif sur les tâches, RAM/VRAM et latence réelles |

SQLite fournit des transactions atomiques ; un fichier de résultat et des effets externes ne deviennent pas pour autant une transaction unique. Temporal est une option pertinente pour des workflows distribués ; sa documentation demande aussi de traiter l’idempotence des Activities. Un changement de plateforme ne dispense donc pas du contrat de l’effet réel. Le choix local ci-dessus est une décision adaptée à ce déploiement, pas une mesure prouvant Temporal moins performant. Sources primaires : [SQLite — Atomic Commit](https://www.sqlite.org/atomiccommit.html), [Temporal — Activity definition et idempotence](https://github.com/temporalio/documentation/blob/main/docs/encyclopedia/activities/activity-definition.mdx). Les opérations de coque convexe et d’intersection utilisées sont celles documentées par [Manifold](https://manifoldcad.org/docs/html/classmanifold_1_1_manifold.html) ; leur existence ne certifie pas l’ajustement d’une pièce imprimée.

### 5.2 Développer davantage l’IA : besoins, méthode et preuves attendues

| Priorité | Capacité absente ou encore limitée | Développement adapté / alternative à éviter | Preuve requise avant de la déclarer opérationnelle |
|---|---|---|---|
| P0 | Reprise propre des moteurs autres que la 3D | Adapter le reçu commun aux manifests Image, Forge, Code et Voix avec identités des étapes et artefacts ; conserver les adaptateurs de moteur, plutôt qu’un simple bouton « retry » global | Couper le contrôleur et le worker avant/après chaque commit ; retrouver les octets sans répéter un effet accepté ; garder l’inconnu sans reçu |
| P0 | Contrat de résultat partagé entre tous les parcours | Un état de projet et des obligations séparées : technique, sémantique, fabrication, physique ; adaptateurs frontend/CLI vers le même contrat plutôt qu’une réécriture générale en une fois | Même demande et fichiers d’entrée, mêmes obligations et hashes accessibles depuis PC/téléphone/CLI ; état de build et moteur effectivement chargé visibles |
| P0 | Placement réellement fabricable des interfaces | Calculer les parois locales, volume disponible, accès outil, jeu, trajet, démontabilité et occlusion depuis les maillages et caractéristiques de fabrication ; réviser les coupes en conservant la source | Solides fermés, pas de pénétration, épaisseur locale vérifiée, outil introduisible et contraintes respectées. Essais de calibration requis pour ajustement réel |
| P1 | Couleurs fines ou petits détails UV pouvant être manqués | Échantillonnage adaptatif des textures et raffinement des régions de surface ; distinguer couleur de repérage, texture et filament. Comparer palette, surfaces et coût de montage | Corpus avec yeux, bandes, motifs et régions fines ; fidélité multi-vues et conservation de volume ; source jamais remplacée par un objet simplifié sans accord |
| P1 | Recherche de séquence d’assemblage | Graphe des dépendances, dépose inverse, insertion, accès des vis, composants non imprimables et câbles ; employer le contrôle développé comme primitive du planificateur | Séquence couvrant toutes les pièces, absence de pénétration à chaque étape et preuve du passage des outils. Une vue éclatée seule n’est pas une séquence |
| P1 | Solides concaves ou insertion avec rotation | Décomposition conservatrice affinée / convexes multiples, puis solveur continu adapté aux rotations et articulations ; refinements déclenchés par une incertitude réelle | Contre-exemples inter-échantillons, trajectoires complexes, couverture et budgets ; ne jamais convertir le dépassement de budget en succès ou impossibilité |
| P1 | Comparaison fiable de modèles et de prompts | Corpus aveugle par domaine : objets, relations, quantités, sources, contraintes, code, français, calculs ; budget contextuel et matériel fixés | Répétitions, seeds lorsque disponibles, taux d’échec, qualité annotée, mémoire, temps à froid/chaud, p50/p95 ; poids différents évalués avec le même contrat |
| P1 | Ordonnanceur ressources entièrement commun | Réservations GPU/RAM par étape et décharge vérifiée, admission durable, coûts mesurés ; pas une multiplication de générations simultanées sur une seule VRAM | Scénarios LLM + vision + Comfy + 3D, mémoire/p95/file mesurés, absence de double admission ; le plafond mémoire ne garantit pas l’absence de gel système |
| P1 | Estimation de durée trop pauvre pour projets complexes | Historique par moteur/modèle/domaine et par étape, intervalles et confiance, charge réelle ; estimation révisée pendant le travail. **Frontend développé le 12/11 (§ 1.37)** : historique local par module/modèle et par étape, quartiles, vitesse mesurée, médiane serveur, états « en préparation » et « plus long que d’habitude » | Calibration sur missions réelles, erreurs mesurées et inconnus affichés ; pas de compte à rebours inventé lors du premier projet. La calibration réelle reste à produire |
| P1 | Réparation guidée par le résultat de l’essai | Réutiliser `mission_recovery` : hypothèse liée à l’objectif, preuve d’échec, essai discriminant, correction ciblée et recontrôle identique ; ne pas seulement changer la formulation du prompt | Régressions où répéter la même observation ne compte pas comme progrès ; budget, alternative et cause conservés ; pas d’abandon selon une catégorie de projet |
| P1 | Fournitures réellement compatibles avec la mécanique/électronique | Dimensions et fiches primaires, calculs courant/couple/section, interface mécanique, accès et nomenclature sourcée ; enveloppe supposée tant qu’aucun CAD mesuré ne la remplace | Compatibilité chiffrée, marges et incertitudes, sources datées, essais appropriés. Aucun moteur/capteur imposé à tous les projets |
| P1 | Dossier entièrement reproductible hors machine | Archiver sources, contraintes, versions, inputs, preuves, scripts, modèles exportés et montage ; chemins portables et vérification des contenus | Réexécuter les tests depuis l’archive dans un environnement propre ; comparer géométrie, BOM et hashes ; pas de chemins absolus cassés après nettoyage |
| P2 | Relecture sémantique trop dépendante du générateur | Séparer contrôles déterministes et revue multi-vues appropriée au domaine ; confronter la sortie au cahier des charges, pas seulement à une note | Corpus externe à la génération ; quantités, relations, identité, texte et dimensions détectés indépendamment ; défauts expliqués et corrigés |
| P2 | Superviser durablement les builds et tous les OS | Identité du build chargé et diagnostics de readiness par surface ; install neuve et vraie fenêtre d’appairage sur chaque OS | CI des contrats + essais GUI physiques ; tunnel stable, mises à jour sans casser missions actives, erreurs exploitables |

Ces lignes restent des **propositions tant que leurs preuves ne sont pas produites**. Les reçus 3D, le suivi de progression borné, le contrôle d’insertion droite, son outil CLI, son endpoint et son bouton viewer sont développés dans cette évolution. Le module mathématique ne remplace ni CAD paramétrique intelligent, ni recherche de tous les montages possibles, ni essais physiques. L’IA doit pouvoir affiner une hypothèse et rechercher une autre méthode sans inventer une approbation lorsque les données ou le solveur manquent.

<a id="interface"></a>
## 6. Interface et état

### 6.1 Structure React

`src/main.tsx` monte l’application. `App.tsx` assemble navigation, overlays, skins, états globaux, recherche, voix et diagnostics. Les vues sont chargées paresseusement et protégées par des frontières d’erreur. `utils/uiSkinViews.ts::pickView()` choisit un loader selon le skin et ses fallback ; l’existence d’une ancienne vue ne signifie pas qu’elle est morte.

Les familles Aurora V1, V3, V4 et Manga coexistent dans `src/views/` et `src/components/`. Les interfaces mobiles peuvent déléguer à `MobileGrimoire`. `utils/runtime.ts` distingue navigateur, Tauri et cloud/tunnel ; `getBridgeUrl()` utilise HTTP local hors mode distant et des URL relatives dans le chemin cloud.

`hooks/useTauri.ts` est une couche essentielle : commandes Tauri, accès Ollama/ComfyUI, requêtes bridge, progrès Python et adaptation de transport. Le nom ne signifie pas « réservé au natif ». Le code possède aussi une adaptation Node pour éviter qu’un timeout HTTP générique interrompe une commande longue correctement autorisée.

### 6.1.1 Navigation mobile V4 corrigée (11 octobre 2026)

Une reproduction avec le véritable user-agent Pixel 7 montre que `ShellRouter` réservait V4 aux ordinateurs ; le téléphone sélectionné V4 ouvrait pourtant `MobileGrimoire`. Les précédents essais à petite résolution avec user-agent ordinateur ne couvraient pas cette branche. V4 utilise désormais le même hôte persistant sur téléphone, tablette et ordinateur. Les choix explicites V1/V3 restent disponibles.

Sur écran compact, une barre fixe Chat/Image/3D/Modules remplace la navigation globale par swipe et molette horizontale, retirée pour laisser les gestes au navigateur et aux viewers. Le menu des modules est un dialogue modal avec fermeture, focus natif et défilement en paysage. Le chat réduit ses actions secondaires à deux menus, agrandit les contrôles et utilise des indications adaptées au téléphone. Le bouton vocal flottant est masqué dans ce mode car la commande vocale reste dans l’en-tête ; il ne recouvre plus Modules. Les zones sûres des appareils sont prises en compte.

Validation : `npm run check` et `AURORA_TEST_URL=<tunnel actif> npm run test:mobile`. Le test versionné `application/scripts/mobile-navigation.mjs` utilise les profils Chromium Pixel 7, iPhone 13, iPad Mini et Desktop Chrome : routage V4, navigation vers les modules, conservation du brouillon, absence de changement sur gestes horizontaux, dialogue, cibles tactiles et paysage. Il ne valide ni Safari réel, ni le clavier virtuel physique, ni toutes les générations. Captures et journaux privés : `~/maintenance-aurora-2026-10-11/mobile-redesign/`. Le bundle web reconstruit est servi par le bridge public ; `aurora-live` conserve la publication de l’adresse et de la santé du bridge, distincte de la qualité de génération.

### 6.2 État et persistance

`stores/appStore.ts` gère navigation, matériel, services, travaux, profils, modèles et packs d’assets. Les stores de chat, historique par module, Cowork, apprentissage et brouillons ont leurs propres responsabilités. Les blobs d’images passent notamment par `utils/blobStore.ts`; une URL `blob:` seule n’est pas une référence durable ni transférable à un autre client.

Ne pas réunir tous les stores dans une seule persistance sans migration. Distinguer données utilisateur, état transitoire d’UI, état de tâche serveur et cache. Le partage d’une origine web change le périmètre du stockage local et ne remplace pas des sessions serveur.

### 6.2.1 Espace persistant piloté depuis le téléphone (11 octobre 2026)

**Problème observé et choix.** Plusieurs générations continuent côté ComfyUI/Python, mais les étapes suivantes sont encore orchestrées dans le navigateur : fermer le téléphone peut arrêter ce pilote, même avec un identifiant sauvegardé. `/workspace` ouvre une session de navigateur **sur le PC**, pilotée par le téléphone. Le même frontend et les mêmes orchestrateurs s’y exécutent ; quitter, fermer ou recharger le contrôleur ne ferme pas cette session. Cela couvre les parcours existants conversation, image, code, dessin et 3D, y compris la préparation d’assemblage et les états de rendu. Cela ne réintroduit pas une chaîne vidéo indépendante supprimée du code : le module Vidéo reste actuellement routé vers Conversation.

**Contrats.** `application/scripts/persistent-workspace.mjs` écoute exclusivement sur `127.0.0.1:3034`. `application/persistent_workspace_api.py`, enregistré dans le blueprint d’assets, expose la page et les routes `/api/workspace-session`, `/frame`, `/action`, `/download/<id>`. Création, reconnexion, images, actions et téléchargements exigent les mêmes contrôles d’accès locaux/admin/extension. La session est séparée par une empreinte SHA-256 du credential Bearer, calculée dans le gateway ; un identifiant fourni par le client ne choisit pas un propriétaire. Le service interne emploie un secret distinct, jamais envoyé au navigateur utilisateur. Les profils, historiques et fichiers téléchargés vivent dans `application/.aurora/persistent-workspace`, hors des assets publics et du suivi Git. Trois espaces maximum sont conservés ; aucune expiration liée à l’absence du téléphone ne tue un calcul. Deux reconnexions simultanées partagent la même création.

**Interface.** Le lien « Espace persistant sur le PC » dans V4 et celui du menu Modules ouvrent `/workspace`. Saisie et sélection utilisent des contrôles locaux au téléphone ; les champs secrets restent masqués. Import de fichiers, défilement, rotation/pincement des canvases, réglages des iframes, onglets ouverts par les viewers et récupération des téléchargements sont relayés. Les liens d’assets livrés peuvent aussi ouvrir les rendus directement sur l’appareil, avec leurs contrôles natifs. La reconnexion adapte le viewport sans recharger l’onglet du PC ni relancer son travail. Le navigateur distant utilise un rendu de densité 2, des captures JPEG et un suivi plus fréquent pendant les interactions ; cela coûte un navigateur supplémentaire sur le PC et ajoute une latence réseau. Le microphone et l’audio en direct ne sont pas relayés : ils restent dans l’interface normale. Le mode ordinaire ne devient pas implicitement persistant ; démarrer dans cet espace est nécessaire pour la garantie de continuité du pilote frontend.

**Exploitation et limites.** Node.js, les dépendances npm et Chromium Playwright sont requis (`npm ci`, `npx playwright install --with-deps chromium` dans `application/`). `npm run workspace:serve` fournit le lancement portable ; `python3 scripts/linux/install-workspace-service.py` installe le service utilisateur indépendant `aurora-workspace.service` sur Linux. Ici il est activé et démarré ; le bridge utilise ce service et peut démarrer Node comme solution de repli ailleurs. Le service indépendant garde le navigateur lors d’un redémarrage du bridge, mais une tâche backend interrompue par ce redémarrage ne bénéficie pas d’une garantie de reprise universelle. Le PC et les moteurs doivent rester en fonctionnement. Une extinction ou un arrêt du navigateur résident peut interrompre les pipelines ; les historiques sauvegardés ne sont pas un checkpoint universel de leurs piles JavaScript. Aucun travail n’est relancé automatiquement. Après changement de tunnel, ouvrir `/workspace` sur la nouvelle adresse et utiliser la même clé retrouve le service résident ; aucune dépendance à l’ancien domaine n’est conservée dans son frontend local.

**Validation.** `npm run check`, `npm run test:workspace` et les huit tests `tests_agi/test_persistent_workspace_api.py` passent. Le contrat navigateur lance un véritable service sur une origine locale de test : calcul asynchrone terminé pendant l’absence du contrôleur, reconnexion sans double soumission, création concurrente unique, deux propriétaires isolés, brouillon, téléchargement et onglets de viewer. Ce calcul substitué ne prouve pas la qualité de génération d’un modèle. Le tunnel public est vérifié avec les profils Chromium Pixel 7 et iPhone 13 : fermeture complète du contrôleur, reconnexion, rechargement et brouillon retrouvé. Un export réel du vase existant à 340 mm avec le profil Ender-3 V3 SE termine après fermeture du téléphone ; les vues assemblée et éclatée sont retrouvées et commutées après retour et refresh. Les tests de navigation mobile V4 restent verts sur téléphone, tablette et ordinateur émulés. Preuves privées : `~/maintenance-aurora-2026-10-11/persistent-workspace/`. Le workflow `persistent-workspace.yml` exécute le contrat navigateur sous Linux, Windows et macOS ; son résultat doit être distingué des essais publics locaux. Safari physique, chaque pipeline GPU complet et le relais audio ne sont pas validés par ces essais.

### 6.2.2 Stabilité de la page mobile (11 octobre 2026)

Le signalement d’une page qui se relance et change d’interface a conduit à corriger des chemins capables de provoquer ce comportement ; son déclencheur exact sur le téléphone physique n’est pas encore prouvé. Le thème actif est désormais conservé dans chaque onglet : une préférence enregistrée ailleurs ne modifie ni ne recharge un module ouvert. Un choix explicite dans les réglages conserve son fonctionnement. Après montage de l’interface, une erreur de chunk affiche une commande de rechargement volontaire, sans relancer la page automatiquement. La récupération automatique reste bornée à deux essais lorsque la racine est vide ; son compteur n’est plus effacé par le simple montage d’un fallback.

Le contrôleur `/workspace` décode chaque image avant son affichage, garde les commandes en place pendant les gestes et ne relaie plus les variations de hauteur dues aux barres du navigateur ; un changement de largeur significatif adapte toujours la session distante. Le test `application/scripts/test-interface-stability.mjs` vérifie les changements de thème entre onglets, les erreurs de chunk répétées avec brouillon conservé, et les redimensionnements et gestes du contrôleur. Les profils navigateur émulés ne remplacent pas une vérification sur le téléphone de l’utilisateur. Aucun worker, daemon ou travail utilisateur n’a été redémarré pour appliquer ces corrections web.

### 6.2.3 Authentification mobile et fabrication dimensionnée (11 octobre 2026)

Le 403 public de `/api/python/run-async` est expliqué par les appels frontend sans credential. `src/utils/bridgeAuth.ts` fournit désormais un transport commun à `useTauri`, `pythonJobClient` et `EngineeringExportPanel`, avec la clé de session déjà employée par `/workspace`. Il limite l’envoi de la clé à l’origine du bridge, présente une connexion native si le garde serveur répond `forbidden_public`, valide la clé sur un GET de progrès et réessaie une seule fois la requête explicitement refusée avant exécution. Une coupure réseau n’entraîne pas le rejeu d’une mutation. Une erreur d’authentification ou de transport pendant la recherche d’un job Python conservé ne doit pas effacer son identifiant pour lancer un nouveau travail. Le contrôle d’accès serveur reste actif. Les clés ne sont pas incluses dans les artefacts ni les URL.

La préparation d’assemblage exporte maintenant des plaques STL et leurs aperçus GLB, regroupées par affectation de filament, avec placement par rangées dans les marges et espacement des empreintes rectangulaires ; une rotation Z de 90° est autorisée. Il s’agit d’un placement conservateur, pas d’une optimisation globale ni d’un calcul de supports. Le viewer natif propose chaque plaque, l’assemblage et l’éclaté. La sélection assemblé/éclaté du panneau commande l’iframe par message au seul iframe du viewer, avec vérification de la fenêtre parent et du booléen reçu, sans la recharger (y compris entre l’origine Tauri et le bridge HTTP). La restauration WebGL recharge la scène dans la page, pas le document. Un plan de filaments sans coupes impose au moins son nombre de pièces, même lorsque le modèle entre sur le plateau ; les logements et raccords restent contrôlés. Cela ne reconnaît pas automatiquement les volumes d’un œil dans une texture ni les limites sémantiques d’une forme fusionnée : fournir des limites géométriques et plans adaptés reste nécessaire.

Le formulaire de composants accepte une référence, un type capteur/moteur/autre, des bornes XYZ finales en mm, un jeu et une direction d’insertion. Le moteur crée des logements parallélépipédiques ouverts avec enveloppes de paroi et chemins d’accès mesurés. Il refuse les collisions, la matière détachée, les accès incomplets et les coupes traversant ces logements ; les pions évitent leurs enveloppes protégées. Le replay texturé soustrait les mêmes logements et compare son volume aux pièces imprimables. Les dimensions constructeur ne sont pas devinées : il ne s’agit pas encore d’une synthèse autonome de main articulée, de fixations, de transmission, de dimensionnement des efforts ou de schéma électrique. Le manifeste conserve ces limites et les cotes des logements. Le tranchage et une calibration imprimée restent nécessaires.

`engineering_api.py` conserve les reçus et empreintes dans `.aurora/engineering-receipts` (fichiers 0600 sur POSIX, dossier du profil utilisateur sur les autres systèmes), avec contrôle du propriétaire après redémarrage. Un export interrompu sans archive complète est signalé sans être rejoué. Validation locale : tests de géométrie, API et reprise après nouvelle instance Flask ; connexion sur profils Chromium Pixel 7/iPhone 13/ordinateur avec contrôle d’absence de fuite de clé vers une autre origine ; exécution Python réelle authentifiée via le tunnel. Un export public de fixture 340 × 100 × 80 mm sur le profil Ender-3 V3 SE contient deux pièces, deux pions, deux affectations de filament, un logement moteur dimensionné et trois plaques. Les quatre profils Pixel 7/iPhone 13/iPad Mini/ordinateur chargent et commutent les vues assemblées/éclatées/plaques sans erreur JavaScript. Preuves privées : `~/maintenance-aurora-2026-10-11/persistent-workspace/engineering-public-proof.json`. Ces fixtures ne prouvent ni qualité de génération neuronale ni ajustement physique imprimé.

### 6.2.4 Connexion sans clé copiée et conception par objectif (11 octobre 2026)

Le parcours navigateur remplace la saisie de clé par `/connect` : le téléphone affiche un code valable cinq minutes, saisi dans une fenêtre native sur le PC (zenity/kdialog sous Linux, dialogue macOS ou Windows). `/devices` reste le gestionnaire local et le secours lorsque le PC n’a pas de bureau graphique. Aucun courriel, abonnement ou service supplémentaire. Une preuve opaque à usage unique permet de recevoir un cookie HttpOnly, Secure sur le tunnel, SameSite Strict ; seules son empreinte et l'autorisation sont conservées dans `.aurora/devices.json` privé. Les mutations exigent une origine identique au bridge. Le PC peut révoquer un appareil. Le cookie dure au maximum 180 jours et appartient au domaine courant : un nouveau nom de tunnel nécessite une nouvelle validation. Le CLI utilise le même code : après saisie locale, il reçoit et mémorise une autorisation opaque révocable, sans montrer de clé. Son Bearer est vérifié dans le même registre ; l’enregistrement CLI ne recopie pas cette autorisation dans les anciennes clés, pour préserver la révocation. Les clés CLI existantes restent compatibles. Les annulations/expirations refusent l’accès ; un code non ASCII est rejeté sans arrêter le traitement des demandes suivantes. Une approbation via le gestionnaire ferme automatiquement la fenêtre devenue inutile. Les appareils approuvés retrouvent le workspace local du PC ; aucun visiteur public ne peut s'approuver. Le transport frontend reprend uniquement la requête explicitement refusée avec 403, après connexion, sans rejouer une acceptation incertaine.

Le panneau Assemblage propose une **conception par objectif**, distincte de la préparation d'un maillage existant. `engineering_design_api.py` confie l'objectif, les contraintes facultatives et le profil d'imprimante au moteur de missions durable existant : architecture, sélection des éléments nécessaires, recherche de sources, calculs, scripts et tests. Aucun projet de main ou de robot n'est codé comme template. Sans composant imposé, l'agent doit déterminer lui-même la nomenclature et ses spécifications pertinentes ; avec des composants imposés, il doit vérifier leur compatibilité. Hypothèses, preuves et impossibilités doivent être explicites. L'agent travaille dans un dossier dédié ; les missions restent consultables après fermeture du navigateur, avec idempotence de création et reprise explicite selon leur état.

`engineering_project.py` empaquette les **pièces réellement produites** : STL fermés en mm, dimensions dans le volume utile, placement rigide sans changement d'échelle, nomenclature avec références résolues, viewer assemblé/éclaté, représentation SVG issue des géométries, `DOSSIER.md` et HTML imprimable/enregistrable en PDF. Aucun PDF binaire n'est promis par défaut. Les fichiers paramétriques et de tests présents sont inclus. Une mission terminée sans archive ZIP lisible, dossier et manifeste cohérents n'est pas livrée comme prête. Un objectif impossible peut produire un dossier de blocages sans fausses pièces. Les tests de géométrie ne certifient ni résistance, électronique, adhérence, ni ajustement imprimé ; les résultats spécifiques déclarés par l'agent exigent leurs scripts/preuves. Les nomenclatures restent des propositions à confronter aux données constructeur. Chaque export statique d'assemblage reçoit également un dossier fondé sur ses joints, logements et plaques réels.

Validation : compilation/types web réussis ; 63 tests de géométrie, API, dossiers, appareils et workspace. Chromium vérifie la connexion guidée sur Pixel 7, iPhone 13 et ordinateur ; les tests de stabilité couvrent aussi iPad Mini. Sur le vrai tunnel, une validation depuis le PC autorise le téléphone, survit au rafraîchissement, protège les mutations par origine et respecte les flags du cookie ; le gestionnaire public est refusé et la révocation retire effectivement l'accès. Preuve privée : `~/maintenance-aurora-2026-10-11/persistent-workspace/pairing-live-proof.json`. Le panneau de conception est également ouvert sur le vrai tunnel en Pixel 7, iPhone 13 et iPad Mini, sans débordement horizontal ni erreur JavaScript. Une mission réelle de prototype passif a été démarrée avec le modèle installé ; son démarrage et ses actions ne prouvent pas encore la qualité de sa livraison. La validation du moteur de missions ne constitue pas une certification d'ingénierie ou une impression physique.

Les essais de conception ont également exposé des défauts corrigés dans la même chaîne : priorité aux familles de code **déjà installées** pour les missions d'ingénierie, avec la même présélection de ressources et conservation d'un choix explicite `AURORA_DEFAULT_MODEL` ; contexte de mission demandé de 8 192 tokens, sans remplacement/téléchargement de poids. Il s'agit d'un routage heuristique, pas d'une mesure de qualité maximale. Le paquet accepte un dictionnaire ou un fichier JSON local, et les couleurs RGBA en octets ou normalisées. Les scripts et `project_spec.json` sont inclus ; le helper de mission exige les sources avant empaquetage. Le contrôle serveur confronte les pièces au profil d'origine conservé dans le reçu privé, vérifie volumes, dimensions, matrices rigides et égalité des octets avec l'archive. Les résultats de vérification sont mis en cache selon les fichiers pour éviter de relire le ZIP à chaque poll. L'éclaté espace les bornes réelles sans intersection sur son axe ; les plaques sont regroupées par filaments physiques, distincts des couleurs de repérage. La bibliothèque prépare les plaques/aperçus et le dossier ; elle ne certifie pas la fonction mécanique.

Le contrôle de proximité refuse désormais **tout** en-tête de proxy/Cloudflare et exige socket et hôte en boucle locale. Un X-Forwarded-For falsifié à 127.0.0.1 ne doit jamais permettre l'approbation d'un appareil. Le garde des routes sensibles contrôle également les requêtes non locales sans XFF. Le contournement a été reproduit en lecture sur le vrai tunnel, puis corrigé : gestionnaire, page d'appareils et exécution Python refusés avec 403 dans ce cas ; connexion normale et révocation retestées avec succès. `read_file` inspecte désormais les ZIP par métadonnées et CRC, sans extraction ni exécution, dans une limite de 1 024 entrées / 128 MiB ; autres binaires toujours refusés comme texte/CSV. Une reprise dont le daemon est indisponible reste dans un état explicitement réessayable, avec le même identifiant et le checkpoint. La livraison complète dépend encore des vérifications effectives de la mission, pas des seuls messages de succès du modèle. Les artefacts d’une mission interrompue ou échouée restent consultables lorsqu’ils passent les contrôles de fichiers, avec un libellé explicitement provisoire et sans déclarer la mission réussie. Une demande frontend non confirmée conserve son contenu et sa clé d’idempotence après rafraîchissement ; sa reprise ne crée pas un second travail. Les envois de fichiers passent par le même parcours de connexion pour les différents modules. Les API filesystem sont protégées en lecture comme en écriture. Les routes médias/téléchargement publiques sont limitées aux sorties connues ; les sources d’ingénierie et fichiers privés exigent une autorisation, y compris après résolution des symlinks. Un Origin web extérieur ne transforme pas une requête au PC en requête locale de confiance.

Prévisualisation cinématique (12 octobre 2026) : `engineering_motion.py` calcule les transformations depuis un arbre d’articulations fixed/revolute/prismatic/helical ou compound (jusqu’à six coordonnées ordonnées, axes fournis, sans pièces virtuelles), axes et origines mondiaux au repos, limites et positions initiales. Les IDs de conception sont reliés aux STL réellement exportés. Une fixation fixe n’invente aucun mouvement. Les boucles sont décrites par un arbre et des contraintes de fermeture coincident/distance sur les ancrages, avec articulations passives : résolution numérique, résidus explicites et estimation du rang local des contraintes/degrés indépendants (au-delà de 64 coordonnées, mobilité globale explicitement non évaluée), sans prétendre démontrer l’impossibilité physique lorsque le solveur ne converge pas. Les limites restent contrôlées. `path_sample` et `evaluate_motion_case` testent les trajets commandés par échantillonnage et couverture reprenable ; l’absence de collision aux extrémités ne suffit pas. Intersections manifold des solides réels, SHA-256 des fichiers sources, reprise par lots de paires (128 par défaut) et de positions, erreurs explicitement indéterminées. Pas de seuil bloquant à 300 000 faces : chargement des géométries candidates et cache de leurs bornes/empreintes ; capacité par défaut 512 pièces, configurable selon la machine. Le viewer sépare mouvement calculé, éclatement illustratif et plaques, et ne valide pas une couverture partielle. L’archive ouverte seule nécessite Aurora pour ces calculs. Efforts, friction, déformations, flexion des câbles, singularités et collision continue restent à traiter avec données et solveurs adaptés. `engineering_connections.py` compare l’occlusion d’emplacements proposés sur les STL depuis des vues pondérées et vérifie le dégagement d’une enveloppe d’outil fournie ; ce classement ne mesure pas la résistance du collage ou du vissage. Le dossier documente ces comparaisons lorsqu’elles existent. Une fermeture qui exige de déplacer les articulations passives au repos ne modifie pas silencieusement l’assemblage : les matrices et repères doivent être révisés. Les géométries achetées (motorisation, capteurs ou autres selon le projet) peuvent participer à la vue et aux collisions sans être imprimées ni forcées dans le plateau ; provenance déclarée et références BOM obligatoires, enveloppes supposées explicitement signalées. Aucun modèle de main/robot ni animation préfabriquée n’est ajouté.


Continuité et admission (12 octobre 2026) : file SQLite FIFO des missions CLI, ingénierie et générations passant par `useManagedRuntime` et Character Forge. Les tickets frontend sont exécutés par leur pipeline, pas par un second agent ; le daemon lit uniquement les missions qui lui appartiennent. Admission atomique d’un seul projet à la fois par défaut et identifiant d’exécutant distinct pour éviter qu’une même demande soit exécutée par deux interfaces ; attente sans chargement du modèle ni bail d’exécution, annulation atomique avant démarrage, enregistrement séparé du début réel et des temps de file. Les générations gérées annoncent leur ticket dès l’ajout local à la file, attendent leur tour avant préparation, renouvellent leur réservation et conservent la même identité lors d’une coupure réseau. Après entrée dans la génération, la couche runtime ne rejoue plus aveuglément le callback : les pipelines doivent examiner leurs propres checkpoints/résultats. Les trajectoires échantillonnées transmettent les coordonnées passives résolues à la position et au lot suivants afin de conserver une initialisation cohérente ; cela ne certifie pas les branches ni les collisions entre échantillons. Les créneaux frontend de résultat inconnu restent à vérifier ; une interruption n’est jamais présentée comme un succès. `ProjectsPanel` montre état, attente, chargement, critères vérifiés et temps écoulé. Les durées estimées utilisent au moins trois fins mesurées de même modèle/famille (et module pour le frontend) ; sinon « estimation en préparation ». Complexité, reprises et tests peuvent allonger ces durées. Ces garanties concernent les parcours de missions et le runtime géré, pas chaque ancien endpoint externe ou processus tiers.

Retour sur téléphone/PC : module et espace 3D, objectif, projet sélectionné et profils d’imprimante conservés. Le transfert vers le navigateur du PC utilise une liste explicite de clés de navigation/profil/draft, jamais l’ensemble du localStorage ni les secrets, et ne recharge pas une session active. L’initialisation s’applique une seule fois sur l’origine Aurora ; aucun onglet externe ne reçoit ces données. La session annonce la restauration de l’interface et distingue un écran non prêt. La page blanche a été reproduite (session présente, racine sans commandes), puis réparée à l’arrêt des calculs avec stockage de la session conservé. Les builds conservent les chunks immuables encore utilisés par les sessions ouvertes. Le dialogue Projets est rendu dans le document principal et reste accessible sur téléphone. Un rafraîchissement retrouve l’assemblage et la demande acceptée, sans POST de génération supplémentaire. Tests UI sur Pixel 7, iPhone 13, iPad Mini et Chrome bureau ; boîte de suivi rendue hors de l’en-tête avec gestion du clavier, état d’attente/durée, sans débordement horizontal. La reconstruction native est produite localement ; elle ne prétend pas mettre à jour un ancien processus encore ouvert. Le CLI installé est mis à jour depuis un checkout propre, sans publier les travaux locaux préexistants.

Reprises fondées sur des preuves : diagnostic reçoit les erreurs actuelles et les résultats des hypothèses précédentes. Le schéma contraint la citation à un extrait réel de la demande ; une preuve quantitative nouvelle peut renouveler le budget de diagnostic, sans remettre à zéro les critères ni déclarer une réparation réussie. Les jalons mesurés sont distincts des critères actuellement valides : une vérification ultérieure peut invalider ces derniers, et tous doivent être revérifiés avant conclusion. Les limites de ressources et absence de proposition admissible restent explicites et les checkpoints conservés.

Validation de cette évolution : 487 tests locaux et 206 sous-tests réussis avant les extensions finales de cinématique/provenance ; tests ciblés de ces extensions exécutés séparément. Lecture des rapports explicitement en UTF-8, y compris sous Windows (le décodage système avait rendu incohérent un titre accentué avec son archive). Vérification : 56 tests ciblés et 24 sous-tests réussis ; rotation autour d’un axe déclaré, chaîne de deux articulations, translation, pas hélicoïdal, collisions de solides réels, refus des limites/cycles et accès API. Viewer piloté dans Chromium avec profils Pixel 7, iPhone 13 et bureau : volume de pénétration mesuré, séparation plaques/mouvement, aucune erreur JS ni débordement horizontal. Le vrai tunnel refuse les routes de fichiers privés, upload, lecture filesystem et gestionnaire, même avec XFF falsifié (fixtures non secrètes). Le prototype IA de cette session ne constitue pas une validation autonome complète : modifications de design.py/tests.py après archivage, livraison correctement refusée.

### 6.2.5 Reprise et accès aux résultats des missions CLI 3D (12 octobre 2026)

Dans le viewer 3D natif et web, le statut `done` du job Python signale la fin du processus. La reprise marque la mission terminée après un code de sortie nul, un résultat explicite `ok: true` et la présence du maillage déclaré. En cas d’échec, elle conserve le motif dans l’état de mission et affiche le fichier disponible dans le viewer compact comme aperçu non validé. Les tests simulent les réponses terminales du bridge et les vérifications de présence, sans lancer le pipeline.

La demande réelle de loutre 3D a échoué sur des recherches répétées d’un outil dont le nom était inventé, et non sur une géométrie produite. Le décodage de `inspect_tool` et `run_tool` est maintenant contraint aux scripts réellement observés : sélection initiale découverte, puis noms retournés par `list_tools` ou créés avec succès. Les nouveaux outils restent découvrables ; aucun sujet de figurine n’est fourni comme template. Une énumération de tout le catalogue est évitée pour borner la grammaire de décodage. Le contexte spécialisé rappelle de préserver le sujet, le maillage texturé et les limites de fabrication, sans remplacer une figurine complexe par une primitive.

La reprise du cas réel a également mesuré un contexte natif de 4 096 tokens devenu insuffisant. L’agent peut demander une capacité supérieure avant l’inférence, calculée depuis les faits obligatoires, bornée par `AURORA_AUTO_CONTEXT_MAX_TOKENS` (8 192 par défaut) et par une vérification de mémoire libre. Il vérifie ensuite la fenêtre effective du moteur. Cette adaptation ne rejoue aucune action. Après inspection réussie d’un vrai script, un plan révisable est exigé. Les demandes visuelles 3D explicites disposent de `generate_3d`, qui lance le pipeline réel dans le dossier de livraison, conserve les reçus et interdit de rejouer une génération de résultat inconnu. Les commandes CAD, de programmation et méthodes explicitement nommées restent distinctes. Pour une action de module déjà déterminée par la demande, une nouvelle inférence uniquement pour recopier cet appel n’est pas nécessaire.

`engineering_color_parts.py` calcule des inserts fermés depuis les couleurs de faces ou les UV réels et la palette choisie par le concepteur, avec un noyau interne. Les tests comparent l’union reconstruite au solide source et refusent palettes sans région mesurée, parois moyennes insuffisantes et dépassement de plateau sans réduire silencieusement l’échelle. Les faces courbes sont testées. Le candidat contient source GLB, STL, paramètres, script portable de reconstruction, tests exécutables et preuves ; les interfaces sont internes, sans pion ajouté à un point arbitraire. Les épaisseurs locales minimales, jeux, insertion et fixation restent à vérifier : les blocages sont conservés dans le dossier, pas présentés comme approuvés.

Depuis le viewer d’un résultat CLI, « Préparer l’assemblage / impression » transmet la référence réelle au panneau ingénierie. L’API copie un GLB complet et son empreinte dans le dossier du nouveau projet, avec idempotence ; elle refuse les chemins sortants. L’objectif demande de préserver ce modèle, plutôt que reconstruire une primitive approximative. `source_assets` permet d’inclure modèle et preuves dans l’archive. Modèle original et assemblage/éclaté/plaques utilisent des liens et viewers distincts. Les estimations des missions CLI distinguent désormais aussi le domaine 3D des autres tâches.

`ProjectsPanel` identifie le domaine 3D des anciennes missions ayant des marqueurs explicites et montre l’échec conservé, une reprise volontaire des missions durables et les maillages GLB réellement enregistrés dans leur dossier de livraison. Le viewer `/api/projects/<id>/viewer/viewer.html` appartient au logiciel ; aucune page HTML générée par l’agent n’est exécutée par cette route. Accès réservé au PC et aux appareils approuvés, fichiers confinés au dossier de livraison, liens symboliques sortants refusés, ressources externes refusées par le chargeur. Inspection par rotation/zoom et affichage original/géométrie pure, distincts du viewer d’assemblage imprimable. La reprise conserve l’identifiant et les preuves ; elle ne transforme pas un calcul de résultat inconnu en réussite. Le CLI affiche le domaine 3D à côté du dialogue de mission ; le titre de l’onglet ne sert pas de moteur de routage.

Tests locaux : 508 tests et 206 sous-tests sur le passage complet ; régressions finales exécutées séparément, et 30 tests ciblés CLI. Viewer piloté sur Pixel 7, iPhone 13, iPad Mini et ordinateur, avec réel GLB de fixture, rotation observée dans les pixels rendus, géométrie pure et absence de débordement. Ces fixtures ne valident pas la fidélité de la loutre neuronale. Le préflight réel signale les moteurs TRELLIS et Hunyuan disponibles. La reprise a effectivement lancé le pipeline, déchargé les pairs GPU et détecté deux entités liées ; la génération finale et sa fidélité ne sont pas encore validées au moment de cette mise à jour. La séparation de couleurs d’une texture fusionnée en volumes fermés, les interfaces cachées et l’ajustement physique restent des critères à produire et vérifier sur les géométries du projet, jamais déduits de la seule couleur affichée.

### 6.2.6 Télémétrie d’ingénierie, métrologie d’assemblage, interférences booléennes 3D, splats STL temps réel et coordination GPU (16 octobre 2026)

Pour éliminer toute perte de repère et tout archétype codé en dur lors de la conception de projets multi-pièces et de la préparation d’assemblage sur poste local, mobile ou tunnel :
- `engineering_design_api.py` enrichit chaque réponse `/api/3d/design` d’un objet `telemetry` calculé depuis les événements réels du `MissionStore` et l’inspection du dossier (`project.json`, `assembly.json`, `design.py`, `tests.py`, `*.stl`, `engineering-project.zip`) avec cache LRU d’inspection STL (`_stl_live_snapshot`) : avancement `progress_pct`, phase courante, jalons en 6 étapes, statut des 5 sous-agents spécialisés (`sub_agents`), critères vérifiés, dernières opérations exécutées, liste des fichiers présents et synthèse `draft_summary` incluant dès l’écriture des premiers fichiers `.stl` sur disque un échantillonnage direct des sommets 3D (`sample_points_mm`), les boîtes englobantes (`bounds_mm`), la surface (`surface_area_mm2`), la masse estimée (`estimated_mass_g`) et la précision globale (`assembly_precision`). Le budget de contexte des missions d’ingénierie passe à `16 384` tokens par défaut (`AURORA_ENGINEERING_CONTEXT_TOKENS`) et le délai de lecture inter-blocs d’Ollama (`AURORA_MODEL_READ_TIMEOUT` dans `agi_core/llm_gateway.py`) passe à `900` secondes pour privilégier la précision des grands modèles locaux (`qwen3-coder-next:q4_K_M`).
- `threeDSubAgentsOrchestrator.ts` et `HolographicSplatLoader.tsx` projettent directement les sommets 3D réels (`sample_points_mm`), les boîtes englobantes et les axes d’articulation mesurés dans le nuage de splats gaussiens 3D (ou une grille volumétrique abstraite purement mathématique avant le premier STL, sans aucun preset ni objet codé en dur), tout en maintenant un chronomètre/ETA continu et la reprise automatique de mission.
- `engineering_project.py` calcule la métrologie complète de chaque pièce (`surface_area_mm2`, `estimated_mass_g` selon densité matière, `center_of_mass_mm`, `assembled_bounds_mm`, `face_count`, `vertex_count`, `euler_number`), un vecteur d’éclatement 3D radial et cinématique (`explosion_vector_3d_mm`) ainsi que le bilan `assembly_precision` : volume/surface/masse totaux, centre de gravité global pondéré, polygone de sustentation XY, stabilité statique au repos `stable_at_rest`, marge `stability_margin_mm`, jeux d’interface AABB `interface_clearances` et **contrôle exact d’interférence booléenne 3D au repos** (`manifold3d` 64 bits : `collision_free_at_rest`, `rest_interference_volume_mm3` et `rest_interferences` avec vecteur de séparation correctif `repair_translation_mm` en mm). La fonction `assert_assembly_quality(report, root='.', max_interference_mm3=0.05, require_static_stability=False)` (exportée dans `fabrication.py`) permet aux scripts `tests.py` de certifier l’absence de pénétration volumique 3D et la convergence des boucles cinématiques.
- `engineering_insertion.py` complète les normales de surface dominantes par des directions diagonales normalisées déterministes jusqu’à `limit=12` dans `insertion_directions` et expose `find_clear_insertion(report, root, part_id)` pour identifier automatiquement le plus court trajet d’extraction rectiligne sans collision. `engineering_mesh.py::inspect_mesh` ajoute `surface_area_mm2`, `estimated_mass_g`, `characteristic_thickness_mm`, `center_of_mass_mm` et `euler_number` au diagnostic pré-découpe.
- `comfy_runtime.py` fournit `gpu_status()` (inspection temps réel du noyau, du pilote et de la VRAM via `nvidia-smi`) et `reclaim_ollama_vram()` (`keep_alive=0` avant travaux GPU lourds), exposés avec `kaggleReady` dans `/api/code/agents-status` (`code_skills_api.py`).
- `engineering_viewer.html`, `EngineeringDesignPanel.tsx`, `EngineeringExportPanel.tsx`, `ProjectsPanel.tsx` et `ModelView.tsx` intègrent l’inspecteur métrologique complet (masse totale, volume/surface, centre de gravité, équilibre statique, interférence booléenne 3D au repos et vecteurs de correction), l’éclatement 3D radial/cinématique avec lignes guides, le plan de coupe X/Y/Z et l’aperçu 3D interactif embarqué.

### 6.2.7 Visibilité du module Business dans le menu latéral, transparence optique mesurée 3D, cinématique active et métrologie anti-faux-positifs (16 octobre 2026)

- **Menu de navigation gauche et parité d’accès Business :** `AuroraV4AppShell.tsx` affiche désormais sous chaque icône du dock gauche un libellé court visible (`Chat`, `Image`, `Code`, `Dessin`, `3D`, `Acad.`, `Cyber`, `Voix`, `Cowork`, `Business`), un badge ambre `LAB` sur le module Business et une carte d’infobulle en `position: fixed` (`left: 84px`) qui n’est jamais rognée par le conteneur défilant `overflowY: auto`. `AuroraV1AppShell.tsx` rend la liste latérale `SIDE_MODULES` défilable (`overflowY: auto, minHeight: 0`) afin que le 11e module `Business` reste accessible quelle que soit la hauteur d’écran. `SpatialCanvas.tsx` ajoute le raccourci clavier `Ctrl/Cmd+9` vers `business`, et `fxBus.ts`, `mascots.tsx`, `scenes.ts`, `SidebarPersona.tsx` et `auroraAgents.ts` enregistrent l’agent compagnon dédié `Sovereign` (Simulation Économique, Risk & Multi-Agent Council).
- **Transparence optique 3D mesurée et inspection X-Ray :** `ModelView.tsx`, `engineering_viewer.html` et `EngineeringDesignPanel.tsx` intègrent un contrôle optique physique (`5 %` à `100 %` d’opacité, presets d’indice de réfraction `IOR` de l’Air `1.000` au Diamant `2.417` en passant par l’Eau `1.333`, le PMMA `1.490`, le Verre Crown `1.520`, le Polycarbonate `1.585` et le Saphir `1.770`, mode `X-Ray` sans écriture Z `depthWrite: false` en `DoubleSide`, portée `Tout` ou `Pièce sélectionnée`). Ils calculent et affichent la réflectance de Fresnel $R_0 = ((n-1)/(n+1))^2$, la transmission optique effective de Beer-Lambert $T_{\text{eff}}\%$ et **l’épaisseur locale réelle de paroi en `mm`** mesurée par lancer de rayon Three.js (`_measureLocalWallThicknessMm` / `measureRaycastThicknessMm` le long de `-normale` jusqu’à la face opposée du solide) lors du clic sur une pièce.
- **Mouvements 3D réels lorsque le bouton d’animation est actif :** dans `ModelView.tsx`, l’activation de `🎬 Mouvement ON` / `playAnimations` mesure le déplacement réel des nœuds (`activePartsCount`, `RPM`, `mm/s`) sur les clips glTF lorsqu’ils existent, et pilote sinon en temps réel (`useFrame`) une loi cinématique physique sur les sous-pièces ou le modèle (`revolute` $\omega = 2\pi \cdot \text{RPM}/60$, `pendulum` gravitationnel $T = 2\pi\sqrt{L/g}$ utilisant la hauteur mesurée $L$, `piston` bielle-manivelle $s(t)$, `hinge` articulé ou `biomechanical` respiration/posture), avec restitution exacte des matrices initiales à l’arrêt. Dans `engineering_viewer.html` et `EngineeringDesignPanel.tsx`, le bouton `▶ Animer le mécanisme` (`aurora-assembly-animate`) balaye continûment les articulations déclarées (`mechanism_joints`) entre leurs bornes `[min, max]` autour de leurs axes et origines réels.
- **Métrologie temps réel et refus des validations fictives :** `AuroraV13DView.tsx` n’affiche plus d’étapes `'done'` ni de compteurs `12 482 verts` codés en dur au repos. `ModelView.tsx` exécute `_computeRealtimeMeshMetrology(root)` sur chaque maillage chargé (somme exacte des aires de triangles, volume tétraédrique signé, étanchéité par demi-arêtes orientées, ratio de platitude et triangles dégénérés), supprime le lissage artificiel `baseFidelityScore` (`90..98`) et bloque tout badge `QA PASS` dès qu’un rejet d’acceptation (`finalAcceptanceRejectedReason`) ou un défaut géométrique (`mesh_quality_ok === false`) est présent.

### 6.2.8 Unification sur FLUX.2-dev (paysages, scènes réalistes, 4K/8K) et sélection des meilleurs modèles maîtres sur tous les modules (16 octobre 2026)

- **Graphe natif FLUX.2-dev de bout en bout (`utils/fluxWorkflow.ts`, `hooks/useImageViewLogic.ts`, `AuroraV4ImageView.tsx`) :** `createFluxWorkflow` abandonne l’ancien graphe `KSampler` générique et exécute directement le graphe **FLUX.2-dev** complet : `UnetLoaderGGUF` (`flux2-dev-Q4_K_M.gguf`, 20 Go) + `CLIPLoader` (`mistral_3_small_flux2_fp8.safetensors`, 18 Go sur CPU déterministe sans troncature CLIP à 60 mots) + `VAELoader` (`flux2-vae.safetensors`) + `Flux2Scheduler` + `CFGGuider` (exploitant réellement le `negativePrompt` utilisateur et les contraintes négatives de style) + `ReferenceLatent` (supportant 1 ou 2 images de référence/source sans dégradation img2img) + `UpscaleModelLoader` (`RealESRGAN_x4plus.pth`) pour la super-résolution neuronale 4K/8K directement dans le graphe ComfyUI. Les scripts Python `aurora_code/intermodule_assets.py` et `generate_avatar.py` sont également alignés sur `UnetLoaderGGUF` (`flux2-dev-Q4_K_M.gguf`) à la place de l’ancien `flux2_dev_fp8mixed.safetensors`.
- **Paysages, scènes réalistes, panoramas et optique contextuelle (`utils/fluxWorkflow.ts`, `services/imagePromptBuilder.ts`) :** ajout des styles dédiés `landscape` (Paysage Réaliste — moyen-format Hasselblad X2D 24 mm f/8 hyperfocal, diffusion atmosphérique de Rayleigh, micro-textures géologiques et botaniques), `scene_environment` (Scène & Architecture — optique tilt-shift rectiligne 28 mm, illumination globale physique, matériaux PBR), `panorama_360` (Panorama Grand-Angle 21:9) et `macro_8k` (Macro Texture 8K), ainsi que des formats `cinema` (16:9), `panorama` (21:9), `uhd_4k`, `master_8k` et `landscape_8k`. Lorsque le style `realistic` est sélectionné sur un paysage, une scène ou un objet, `buildStyledPrompt` adapte automatiquement l’optique en moyen-format hyperfocal sans injecter les règles de portrait (`85mm f/1.4`, pores de peau).
- **Directeur Artistique IA, Mission Projets et arrêt/reprise à neuf (`services/imagePromptBuilder.ts`, `hooks/useImageViewLogic.ts`) :** `expandHumanImagePromptWithAI` et `buildContextualSceneCompletion` développent dynamiquement les demandes humaines courtes ou implicites en cahier des charges visuel complet pour FLUX.2-dev (sujet, matériaux, lumière et décor complet cohérent du premier plan à l’horizon sans jamais laisser de fond vide), tout en préservant à 100 % les prompts déjà détaillés et en verrouillant l’identité lors des reproductions ou changements de style. Chaque génération d’image s’enregistre immédiatement dans `generationJobs`, `runtimeTask` et `/api/projects`, suit ses 5 étapes (`1. IA Prompt`, `2. Qwen3-VL 30B`, `3. FLUX.2-dev`, `4. RealESRGAN`, `5. Livraison`), sauvegarde automatiquement dans le dossier unifié `output/image/creations/` et permet un arrêt réel immédiat (`onStop` / `resetWorkspaceClean` avec `/proxy/comfy/interrupt` + vidage de file `/proxy/comfy/queue`).
- **Meilleurs modèles installés activés par défaut sur tous les modules (`config/models.ts`, `hooks/useCyberViewLogic.ts`, `services/cyber/*.ts`) :**
  - **Image & Dessin :** `flux2-dev-Q4_K_M.gguf` (20 Go) + `mistral_3_small_flux2_fp8.safetensors` (18 Go) + `flux2-vae.safetensors` + `RealESRGAN_x4plus.pth` + `qwen3-vl:30b` (19 Go) + `orcarouter/Qwen3.8-27B-Uncensored:latest`.
  - **Vision transversale :** `qwen3-vl:30b` (19 Go) activé par défaut partout (`LOCAL_VISION_MODEL`, `VISION_FALLBACK_MODEL`, `selectAdaptiveVisionModel`, `useImageViewLogic.ts`), supprimant toute rétrogradation silencieuse vers `qwen3-vl:8b`.
  - **Code :** `qwen3-coder-next:q4_K_M` (51 Go) + `qwen3-coder:30b` (18 Go) + `deepseek-r1:32b` (19 Go) + `orcarouter/Qwen3.8-27B-Uncensored:latest` + `qwen3-vl:30b`.
  - **Cyber :** `qwen-cyber:latest` (51 Go) câblé comme modèle maître via `selectCyberModel` dans `useCyberViewLogic.ts`, `multiAgentWarRoomOrchestrator.ts`, `zeroDayDiscoveryEngine.ts`, `autonomousToolEngine.ts` et `closedLoopPatchEngine.ts`, épaulé par `deepseek-r1:32b` et Z3 SMT.
  - **3D & Mondes :** `microsoft/TRELLIS.2-4B` + `tencent/Hunyuan3D-2.1` + `tencent/HunyuanWorld-Mirror` + `moge_2_vitl_normal_fp16.safetensors` + `FLUX.2-dev`.
  - **Académie, Sciences, Conversation, Business & Cowork :** `deepseek-r1:32b` (seuil RAM abaissé à 24 Go pour ne jamais brider la machine 30 Go RAM) + `orcarouter/Qwen3.8-27B-Uncensored:latest` (262K contexte) + `qwen3-vl:30b` + `nomic-embed-text:latest`.

### 6.2.9 Consolidation de toutes les branches sur `main`, Ingénieur 3D Autonome et refonte UI Aurora OS Studio Pro (19 octobre 2026)

- **Consolidation intégrale et nettoyage des branches/worktrees :** toutes les fonctionnalités utiles présentes sur les branches locales et distantes (`agents/debug-3d-multiview-monoview-issues`, `ameliorations/3d-fidelite-animation-2026-09-07`, `origin/jules-*`, `origin/feature/enforce-think-blocks-*`, `origin/bolt/memoize-react-markdown-*`) ont été intégrées sur `main` :
  - `application/src/services/threeDAutonomousEngineer.ts` (Ingénieur 3D & CAO autonome bilingue FR/EN : arbitrage Monoview vs Multiview, tolérances géométriques/topologiques Manifold64, résolution PBR 8K/16K et plan de repli OOM) relié à `threeDIntent.ts` et `threeDViewPlanner.ts`.
  - `application/src/utils/modulePreload.ts` (préchargement paresseux au survol du dock à 90 ms).
  - `DELETE /api/projects/<mid>` dans `application/projects_api.py` (en préservant le contrat atomique `409` sur `/cancel`) et action `🗑 Supprimer` dans `ProjectsPanel.tsx`.
  - Alias `run_mcp_tool` dans `agi_core/mission_tools.py`, raisonnement structuré `<think>...</think>` obligatoire dans `codeSystemPromptContracts.ts` / `codeSystemPrompts.ts`, et mémoïsation `ReactMarkdown` dans `CoworkOverlay.tsx`.
  - Suppression des 5 worktrees obsolètes, fermeture des PR dupliquées et suppression des 19 branches locales/distantes obsolètes pour ne conserver que `main`.
- **Refonte UI `Aurora OS Studio Pro` et Cockpit d’Ingénierie (`AuroraV4AppShell.tsx`, `ModuleEngineeringInspector.tsx`, `ProjectsPanel.tsx`, `StudioHero.tsx`) :**
  - Ajout de `ModuleEngineeringInspector.tsx` dans la barre supérieure V4 (`Ingénierie & Précision · N agents`), exposant pour le module actif la télémétrie matérielle (GPU/VRAM/RAM, Ollama `:11434`, ComfyUI `:8188`), la pile technologique, la chaîne d’exécution déterministe, les portes de précision, le simulateur interactif d’Ingénieur 3D & CAO autonome et les sous-agents appliquants chirurgicaux avec leur périmètre exclusif.
  - Refonte Studio Pro de `AuroraV4AppShell.tsx` (barre supérieure 54 px avec fil d’Ariane Agent Maître, dock gauche à préchargement au survol, et respect strict du contrat mobile `application/scripts/mobile-navigation.mjs` sur Pixel 7, iPhone 13, iPad Mini et Desktop Chrome), de `ProjectsPanel.tsx` (filtres segmentés, barres de progression, badges d’état et suppression) et de `StudioHero.tsx` (HUD d’ingénierie de précision conservant les sélecteurs `.manga-hero*` et `.manga-diag*`).

### 6.2.10 Regroupement des branches sur `main` (12 novembre 2026)

Chaque branche a été comparée à `main` par son contenu (diff, `merge-tree`, typecheck), puis chaque recommandation de fusion a été soumise à un relecteur chargé de la réfuter.

- **Fusionnées par PR :**
  - #21, la boucle professeur (§ 1.36).
  - #22, l'écran de génération (§ 1.37). Elle apporte aussi les deux correctifs Windows des tests du professeur : le séparateur de chemin dans `test_professor_delivery.py` et `SYSTEMROOT` transmis au processus noté par `graders.run_python`.
  - #14, le `memo` de `Bubble` dans `AuroraCoworkView.tsx`, la surface Cowork réellement montée. Un `handleNotion` stable, qui lit `submit` par référence, remplace la fonction recréée à chaque rendu. Mesure dans Chromium headless sur 20 tours (application non lancée) : 0 rendu de bulle par frappe au lieu de 20, et le tour en attente reçoit sa réponse finale sans gel. Avec 100 tours, React en production, sur le conteneur : environ 28 ms par frappe en médiane avant, environ 1 ms après.
- **Fermées sans fusion :**
  - #15, #17, #19 et #20 ne modifient que `ChatBubble` dans `CoworkOverlay.tsx`, que l'application n'affiche plus. Dans `App.tsx`, `CoworkOverlay` n'est créé que dans la prop `fallback` de `SkinSafeView`, qui l'ignore. Ses autres hôtes (`AppShell.tsx`, `AuroraV1CoworkView.tsx`, `AuroraV3CoworkView.tsx`) ne sont importés nulle part.
  - #13 et #18 touchent aussi ce fichier, et leur partie `AuroraCoworkView` fait moins bien que #14. #18 appelle `useCallback` après le `return null` du composant et dépend de `submit`, qui change à chaque frappe. Le `memo` de #13 ne saute aucun rendu.
- **Restes déjà intégrés :** les branches des PR fermées #4, #6 et #9.
  - Les mémoïsations de #4 et #9 sont dans `main` depuis 7508a58 (§ 6.2.9). La fonction de #9 qui interrogeait le serveur MCP a depuis été remplacée par `agi_core/mcp_transport.py`.
  - De #6, il manque seulement une clause du prompt de Glyph et des modifications de tests. Ces modifications font échouer les tests de `main` : `AssertionError: 4 != 3` et `cancelPythonJob is not a function`.
- **Branches restantes :** la session cloud n'a pas le droit de supprimer une branche distante (refus HTTP 403 du proxy). Les branches de ces PR et `claude/charming-mccarthy-f3jyiu` restent donc à supprimer depuis le PC. `claude/lucid-dijkstra-d46v4t` sert encore à la session d'entraînement.
- **Corrigé ensuite le même jour : les liens « Expliquer » de Cowork.** C'était le premier constat ouvert de cette liste.
  - Cause : `defaultUrlTransform` de react-markdown 10.1.0 (`safeProtocol = /^(https?|ircs?|mailto|xmpp)$/i`) remplaçait `cowork://explain/…` par `''`. Les notions arrivaient donc dans le DOM en `<a href="">`. Sur le bundle construit, servi en local et piloté dans Chromium, un clic ou un tap rechargeait la page sans rien envoyer.
  - Correctif dans `application/src/utils/coworkNotionLinks.ts`, utilisé par `Bubble` (`AuroraCoworkView.tsx`). `keepCoworkLinks`, passé en `urlTransform`, ne conserve que le `href` d'un lien qui nomme une notion. Toute autre URL garde l'assainissement par défaut : `javascript:`, `data:`, `vbscript:` et `file:` restent vidés.
  - Le remplacement de `a` rend chaque notion en `<button type="button" class="cowork-notion">`, qui porte son libellé décodé dans `data-cowork-notion`. Sans `href`, ni le clavier, ni le clic milieu, ni « ouvrir dans un nouvel onglet » ne peuvent faire naviguer la WebView Tauri ou la page web/tunnel.
  - Deux défauts du même chemin sont corrigés. Un échappement mal formé écrit par le modèle ne lève plus d'exception (`Th%C3%A9orie%ZZ` donne `Théorie%ZZ`). Les parenthèses du libellé sont échappées : avec une parenthèse non fermée (`[[loi (U=RI]]`), le markdown brut restait affiché.
  - Les options et composants sont des constantes de module, donc `memo(Bubble)` reste efficace. Les styles `.cowork-md .cowork-notion` de `globals.css` annulent la cible tactile de 40 px, qui écarterait les lignes du texte.
  - Parcours touchés : natif et web/tunnel, qui partagent le frontend. Dans ce dépôt, seul `coworkPlanner.ts` demande ces marqueurs au modèle. Le dépôt du CLI n'est pas présent dans ce conteneur et n'a pas été vérifié. `CoworkOverlay.tsx`, que l'application n'affiche pas, garde l'ancien motif et n'est pas modifié.
  - Preuves, test : `npm run test:cowork` lance 9 tests de `scripts/test-cowork-notion-links.mjs` sur les vrais react-markdown et remark-gfm, avec le rendu serveur de React 19. Ils vérifient le `href` conservé, les URL dangereuses vidées, le bouton sans aucune URL `cowork:`, la parenthèse non fermée et l'échappement mal formé. Ils vérifient aussi qu'un texte sans notion est rendu exactement comme par react-markdown seul (notes GFM, titres de liens, liens automatiques, tableaux). Sept mutations du correctif, dont le retrait de `urlTransform`, font chacune échouer au moins un test.
  - Preuves, navigateur : sur le bundle construit, avec un historique Cowork injecté, le clic, Entrée, Espace et un tap en profil Pixel 7 envoient « Explique-moi la notion "…" dans le contexte de cette conversation. ». Aucun ne provoque de navigation, de nouvel onglet ni d'erreur de page. En pointeur grossier, le bouton garde la hauteur d'une ligne (20,9 px). Le même script, sur la version précédente, constate que le clic et le tap rechargent la page sans rien envoyer.
  - Contrôles : `npm run typecheck` et `npm run build` réussissent. `scripts/conformance.mjs` donne le même résultat avant et après le correctif : les 5 défauts qu'il signale sont antérieurs, dont celui du banc Python, absent du conteneur.
  - Non testé : la fenêtre native (WebKitGTK, WebView2), le vrai tunnel et un téléphone physique. Le clic milieu ne départage pas les deux versions, car Chromium headless n'ouvre d'onglet dans aucune ; la garantie vient de l'absence de `href`.
- **Constats ouverts, non corrigés :**
  - Le remplacement des `[[…]]` agit sur le texte brut, y compris dans les blocs et extraits de code. Ainsi `if [[ -f "$x" ]]` devient `if [-f "$x"](cowork://explain/…)`, avant comme après le correctif. Proposition : remplacer les notions dans l'arbre markdown, avec un plugin remark limité aux nœuds de texte hors `code` et `inlineCode`. Critère : un bloc bash contenant `[[ … ]]` reste intact, et les notions du texte restent des boutons.
  - Les liens ordinaires des bulles Cowork n'ont pas de `target`. Dans Chromium, sur le bundle construit, un clic sur un lien `https` remplace la page de l'application. Le comportement de la fenêtre native n'est pas vérifié. Il faut un essai natif avant de choisir entre un nouvel onglet et une ouverture par le système.
  - Sur téléphone (émulation Chromium Pixel 7, 412 px de large), la vue Cowork garde son panneau de capacités et laisse 92 px de large à la conversation. Mesure faite avant et après le correctif.
  - Le prompt de l'Architecte exige un bloc `<think>` (`codeSystemPrompts.ts:36`), puis l'interdit (`codeArchitecturePlanInstructions.ts:16`).
  - `buildExpertEngineeringContractBlock` est importé mais jamais appelé.
  - Sur 523b88b, `doc_master.py --check-code` trouve 266 sources indexées qui diffèrent de `architecture_catalog.json`. Ce catalogue n'a pas été régénéré depuis 4baddbd, et 57 sources dérivaient déjà sur 645aef8. Les sections concernées sont à relire avant de le régénérer. Sur e171851, le contrôle en trouve 273. Le correctif des liens « Expliquer » en ajoute 3 : le test, `coworkNotionLinks.ts` et `globals.css`.
  - Les projections Markdown sont ignorées par Git : dans une copie neuve, lancer `doc_master.py --write` avant le contrôle sans option.
- **Non mesuré :** l'écran de génération sur de vraies générations FLUX.2. Il faut le GPU du PC, avec ComfyUI et les poids FLUX.2-dev, et lancer `npm run real-gen:live` (§ 1.37).

### 6.3 Builds

`application/package.json` définit `typecheck`, `check`, `build`, conformance, Vite et Tauri. `npm run check` enchaîne les types TypeScript et le build Vite. `npm run build` seul ne les remplace pas. `vite.config.ts` définit proxies, chunks et métadonnées de build.

Le bundle `dist` est incorporé au binaire Tauri de release. Mettre à jour `dist` ou le serveur Vite ne suffit pas à mettre à jour un binaire natif déjà compilé. Les options CSP et les capacités hôte se trouvent dans `src-tauri/tauri.conf.json` et les fichiers Rust ; les vérifier lors d’un changement de transport ou d’assets.

<a id="modules"></a>
## 7. Modules fonctionnels et chaînes de traitement

### 7.1 Conversation

Entrées : vues Chat/Conversation et `services/conversationOrchestrator.ts`. Le moteur classe la complexité et l’intention, prépare le contexte, peut rechercher des sources, émet des tokens et des étapes, puis vérifie/affine selon le parcours. Le mode vocal peut raccourcir le chemin. Un cache module-local conserve certaines réponses avec TTL et seuil de similarité.

Composants : `realityAnalyzer.ts`, `intentRouter.ts`, `conversationToneMatcher.ts`, `webResearch.ts`, `conversationVerification.ts`, `modelJson.ts`, `responseCache.ts`, `ollamaStream.ts` et watchdog de premier token. Les citations doivent représenter les sources effectivement consultées. Un cache performant mais ignorant l’historique ou la consigne dégrade la justesse : toute optimisation doit tester les suivis de conversation et les changements de contexte.

### 7.2 Code

Entrée principale : `services/codeOrchestrator.ts::orchestrateCodeGeneration()`. La façade coordonne intention, dossier de mission, préparation, plan, préflight, génération initiale, parsing, assets intermodules, validation/correction et livraison. Les modules `codePipeline*`, `codeGeneration*`, `codeValidation*`, `codeQuality*`, `codeSandbox*` et `codeDelivery*` sont des responsabilités séparées, pas seulement des utilitaires interchangeables.

Le pipeline possède des garde-fous pour préserver le dernier état des fichiers lors d’une interruption et pour distinguer livraison partielle et réussite. Le sandbox, les sorties de build, la jouabilité, l’intégrité web, le design et la conformité à la demande ne sont pas une seule métrique. L’agent général du CLI n’exécute pas nécessairement toutes ces étapes : la parité doit être démontrée sur un même projet et les mêmes critères.

### 7.3 Image

UI : `hooks/useImageViewLogic.ts`, workflows `FLUX.2-dev` (`utils/fluxWorkflow.ts`) et `Kontext` (`utils/fluxKontextWorkflow.ts`), directeur artistique IA (`services/imagePromptBuilder.ts`), recherche de références (`qwen3-vl:30b`), galerie, verrou de génération, suivi 5 étapes, dossier de sortie unifié `output/image/creations/`, historique de seed et reprise de blobs. `services/comfyJobMonitor.ts` suit les travaux et distingue erreurs, attente et sortie.

Moteur Python : `python-services/image_module_engine.py`. Il construit un workflow, soumet à ComfyUI, attend une image et produit un manifeste. Sa version présente contient une attente de 1 800 secondes et des erreurs explicites : l’ancien audit qui décrivait encore 360 secondes ne doit pas être repris comme état actuel. Les contrôles de netteté/contraste ne prouvent pas le respect du sujet.

Fidélité du sujet (texte exact, objet verrouillé, aucune personne non demandée) et synchronisation sur les nœuds ComfyUI réels : § 1.38.

Le modèle configuré et exécuté dans le frontend et le backend est **FLUX.2-dev** avec UNet GGUF `flux2-dev-Q4_K_M.gguf` (20 Go), encodeur `mistral_3_small_flux2_fp8.safetensors` (18 Go), VAE `flux2-vae.safetensors`, conditionnement `ReferenceLatent` et super-résolution `RealESRGAN_x4plus.pth`. Vérifier les fichiers effectivement résolus par ComfyUI, les nodes installés et le workflow exécuté avant d’attribuer une sortie à un modèle.

### 7.4 Dessin et Character Forge

`hooks/useDrawingViewLogic.ts` distingue croquis artistique et explication structurée. Les services de graphe/explication valident la structure et peuvent demander une réparation bornée. Une explication structurée valide peut encore être factuellement fausse : les deux verdicts doivent être séparés.

`services/characterForge.ts` et l’overlay correspondant coordonnent plusieurs étapes et modules. La file Forge utilise aussi l’admission serveur avant tout calcul ; les résultats terminés et les étapes intermédiaires sont persistés. Un rafraîchissement ne transforme plus un calcul en cours en une nouvelle génération : une exécution de résultat inconnu est signalée à vérifier, sans rejeu automatique. La session PC persistante reste le parcours permettant de quitter le contrôleur téléphone tout en continuant le pipeline. Les documents historiques décrivent notamment identité, références, génération, segmentation et livraison ; l’état réel doit être suivi dans les fonctions et sorties du pipeline. Les workflows d’édition doivent conserver seed, références, étape courante et cause d’interruption.

### 7.5 3D et animation

Routage frontend : `threeDIntent.ts`, `threeDViewPlanner.ts`, services de références, motion, mesh et validation glTF. Le pipeline Python `aurora_3d_pipeline.py` s’appuie sur des moteurs spécifiques, génération de références, contrôles géométriques, export et éventuellement rigging/motion.

Les wrappers `python-services/aurora_hunyuan/` incluent l’intégration TRELLIS ; des parcours Hunyuan, Blender procédural, DreamGaussian et photogrammétrie peuvent coexister selon installation et demande. Les noms hérités « hunyuan » ne suffisent pas à déterminer le moteur exécuté. La configuration marque TRELLIS.2 comme expérimental à partir de 24 Go de VRAM, tandis que le poste observé dispose de 16 Go : documenter le profil réel, l’offload et les limites plutôt que promettre une capacité universelle.

Une livraison 3D doit distinguer : fichier lisible, géométrie valide, échelle/axes corrects, matériaux/UV, silhouette conforme, référence respectée, rig utilisable et animation sans déformations excessives. Le validateur GLB ne prouve pas tout cela. Les outils de rescue, sharpen, comparaisons et rendu doivent rester reproductibles.

Le juge automatique 3D de `auto_rl/judges.py` rend quatre vues orthographiques par `auto_rl/render_mesh.py`, puis combine `0,45*topologie + 0,35*clip_moyen + 0,2*clip_pire`. La topologie est `1 - 5*nonmanifold - frontieres - fragments - degeneree`, multipliée par `1/(1 + auto_intersections/faces*20)`. Deux invariants doivent être lus avant de toucher au rendu : le cadrage est calibré sur l'absence de rognage et non sur le score (à 1,35 trois vues sur quatre étaient coupées ; 1,60 ne l'est plus et reste 6/6 gagnant), et le gate de `auto_rl/evaluation.py` compare des deltas candidat-base, pas des scores absolus — un cadrage commun aux trois branches déplace donc les deltas de zéro, tandis que les scores absolus ne sont comparables qu'entre audits rendus pareil. `self_intersections` reste mesuré sur la géométrie complète, jamais sur la boîte cadrée.

Fragmentation des maillages TRELLIS : diagnostic résolu, et une affirmation antérieure était doublement fausse. La cause n'est pas géométrique mais **d'indexation** : la surface est continue au 1e-9, mais chaque îlot de texture reçoit sa propre copie des sommets situés sur la couture. La distance médiane d'un sommet à son plus proche voisin situé dans une *autre* composante vaut exactement 0,000000, et 66,4 % des sommets ont un tel voisin à ≤ 1e-5. Sur la validation 12 pas, 8 103 composantes connexes pour 97 623 faces ; sur la scène Natsu, **951 618** pour 967 762 faces, soit presque un îlot par triangle. Une mesure antérieure concluait à tort que « le soudage ne fusionne que 172 sommets sur 90 609 » : c'était un artefact d'appel, trimesh 4.12 n'a pas de paramètre `tolerance` mais `digits_vertex` (arrondi à N décimales), et le fusionnement « exact » par défaut ne faisait rien.

**Ce que le juge voit, et ne voit pas.** `auto_rl/judges.py` (MeshJudge.score) soude **déjà** une copie (`topo.merge_vertices(merge_tex=True, merge_norm=True)`) avant de compter les composantes. Le juge est donc immunisé contre cet artefact : `fragment` vaut 0,93 à 0,95 sur un maillage non soudé et 0,07 à 0,32 sur le même maillage soudé, et cet écart était déjà capté avant tout correctif. **La soudure n'améliore donc pas le score du juge**, et une mesure de fragmentation prise sans la soudure du juge surestime massivement le gain. Le correctif `auto_rl/weld_fragmented_mesh.py` rapporte désormais les deux mesures séparément (`components_raw_*` pour l'indexation du fichier, `components_judge_*` et `fragment_*` pour la métrique du juge), et son rapport porte `judge_already_welds: true` pour empêcher toute relecture erronée.

**Ce que la soudure apporte réellement.** Trois bénéfices mesurés, tous vérifiés. (1) Elle débloque la décimation, qui l'était réellement : le quadric de pymeshlab est contraint par `preserveboundary=True` et bute sur chaque îlot. Validation 12 pas, cible 40 000 : 97 623 → **58 329** sans soudure, → **39 999** avec. Scène Natsu, cible 45 000 : 967 762 faces obtenues auparavant, **45 000** maintenant, 200,7 Mo → 90,4 Mo. (2) Elle livre des `.glb` dont l'indexation est saine, ce que paient le rendu temps réel, le culling et tout outillage qui ne soude pas. (3) Le rendu est rendu indexation-indépendant : les percentiles de cadrage de `render_mesh.py` portent désormais sur les positions uniques, sinon souder déplaçait les percentiles, donc la caméra, donc les scores CLIP, à forme identique. Mesuré, ce changement vaut +0,00099 de clip moyen (+0,38 %) sur le même maillage.

La soudure est non destructive (l'entrée n'est jamais modifiée, écriture atomique, refus d'écrasement, garde-fou à 0,5 % de faces perdues) et respectueuse de la texture : `merge_tex=True` ne fusionne que des sommets de même position **et** même UV, donc l'atlas n'est jamais écrasé. Vérifié : géométrie des faces identique à 1e-9, normales de faces identiques à 0,0, UV alignées sur les sommets, zéro face perdue sur Natsu. Le coût CLIP de la soudure seule est de -0,0018, et celui de la décimation 21× de Natsu de -0,0102. La fragmentation touchait tous les livrables TRELLIS, y compris un `pipeline-ok` qui mesurait 6 214 composantes. Restent écartés, pour des raisons toujours valides : plus d'étapes de diffusion dégrade la fragmentation (0,074 à 12 pas contre 0,337 à 24) et le remesh supprime les frontières mais ramène l'atlas de 8192² à 2048².

Une scène multi-entités qui échoue doit rester un échec lisible. Sur le run `Natsu_dragneel_enrage_3_4_fond_blanc`, l'orchestrateur a planifié deux entités (`loutre` + `fusil`) et n'a produit que la première : la synthèse FLUX de la référence du fusil a expiré deux fois à 1800 s, le dossier `models/fusil/` ne contenait qu'un journal, et la pipeline est repartie en objet unique alors que le prompt décrivait plusieurs entités. Trois défauts ont rendu ce naufrage muet. La libération VRAM avant paint (`_free_gpu_before_shape`) attendait 20 s puis reprenait en annonçant « VRAM libérée » sans avoir vérifié : la décharge d'un `llama-server` de 13 Go prend environ 100 s, donc FLUX partait en paint avec la VRAM pleine. L'attente est passée à 90 s et le journal dit désormais la mesure, ou prévient quand la libération échoue. `scene_orchestrator` calculait `complete` avec une condition absente du message d'erreur, si bien qu'une entité sans GLB produisait `entites refusees ou composition incomplete: []` et envoyait la maintenance chercher du côté des refus ; les entités sans GLB sont désormais nommées. Enfin `AURORA_FLUX_TIMEOUT_S` permet de borner l'attente FLUX sans toucher au code, la garde de job perdu existante ne déclenchant pas quand le job reste en queue.

Un artefact d'audit référencé n'est pas un résidu de test. `resume_audit` recopie les lignes d'évaluation mais pas les maillages ni les rendus : le rapport final référence 1815 chemins absolus pointant vers le run interrompu qui les contient, et la chaîne `lineage.json` / `config.json` rattache aussi les runs échoués. Supprimer ces runs casse la preuve du gate, pas seulement un historique. Les runs doivent être purgés en même temps que les références, jamais séparément.

Mesure de cadrage, contre un premier relevé trompeur : un contrôle « un pixel de matière au bord » signalait 1 vue rognée sur 4 à 36 pas, ce qui a fait re-investiguer le cadrage. En comptant la bande de bord entière, l'ancien facteur 1,60 ne rogne rien de significatif (0,0 % à 1,0 % de pixels de bord, sur 22 % à 32 % d'occupation) : le signal venait des débris, exclus du cadrage mais toujours rendus. Un cadrage ajusté et recentré par vue double l'occupation (47 % à 51 %) mais porte 10 % de pixels au bord, et n'a pas été retenu faute de validation CLIP. Le facteur 1,60 reste l'état validé (+0,0087 sur le clip moyen, 6/6). Toute affirmation de rognage doit distinguer l'objet coupé de la poussière au bord.

Invariance du rendu à l'indexation : les percentiles de cadrage sont calculés sur les **positions uniques** des sommets, et non sur la liste brute. Sans cela le cadrage dépendait du découpage en triangles : souder des sommets dupliqués déplace les percentiles, donc la caméra, donc les rendus et le score CLIP, alors que la surface est inchangée au 1e-9. Le rendu doit être une fonction de la forme, pas de l'indexation. Mesuré, le passage de l'ancien cadrage au nouveau vaut **+0,00099** de clip moyen (+0,38 %) sur le même maillage, soit une bascule neutre à légèrement favorable et non un décalage de référence pénalisant. Conséquence à retenir : deux artefacts de même forme mais de maillage différent ne doivent plus être comparés sur des scores rendus avec des versions antérieures du cadrage.

### Modifications statiques, identité de la source et bouton Mouvement — 15 octobre

**Défaut et preuve dans le code.** Une continuation purement posturale passait systématiquement par `semantic_animation.py`, même avec Mouvement désactivé. Le type était déduit du nouveau prompt ; une demande courte pouvait devenir `object`, puis être rejetée pour absence de skin. Une pose nouvelle ne change pourtant pas l'anatomie du sujet original. Autre défaut : `findSessionAssets` classait les chemins par stade de traitement sur toute la conversation ; un ancien rig pouvait ainsi masquer un modèle statique plus récent.

**Contrat actuel, remplaçant le routage statique de la section suivante.** `threeDEditPlan.ts` décide du parcours à partir du lien au projet, du bouton Mouvement et des fichiers joints. OFF : pose, scène, style, couleur et texture suivent la reconstruction conditionnée, sans exigence de squelette. Une capture réelle du GLB courant devient la référence, avec repli sur la référence précédente uniquement si elle est lisible ; aucune nouvelle génération sans source n'est présentée comme une modification fidèle. ON et modification purement articulaire : réutilisation directe de la structure existante. ON avec modification visuelle ou de scène : adaptation visuelle avant la phase de mouvement. Le choix du bouton est capturé au lancement et conservé dans le manifeste. Les images multivues précédentes ne peuvent plus court-circuiter une demande de modification en reconstruisant silencieusement la pose d'origine.

L'identité et l'anatomie sont lues dans les manifestes du GLB source puis interprétées depuis son contexte original, pas depuis le seul nom de la pose. Les nouvelles livraisons conservent description, type, rig, source, parcours et choix de mouvement. Les anciennes livraisons sans ces métadonnées restent dépendantes de l'interprétation du contexte ; aucune taxonomie universelle n'est démontrée. `semantic_animation.py --source-description` permet aussi cette séparation en CLI. Un objet rigide sans skin peut recevoir des transformations de ses vrais nœuds de géométrie ; les déplacements sont mesurés sur ses sommets. Cela ne constitue pas une articulation interne inventée. Les matrices affines glTF sont converties en TRS équivalents avant émission des pistes ; un cisaillement non représentable n'est pas masqué.

`--defer-motion` désactive l'obligation d'animation à l'acceptation de la reconstruction ; la validation finale de l'interface applique `--ignore-motion` seulement lorsque le bouton est OFF. Les autres contrôles géométriques restent actifs et les contraintes de posture restent dans la demande. Le rendu de la source reçoit le même signal d'arrêt et la même racine de nettoyage que le calcul. Le viewer recharge le dernier résultat de la conversation, classe seulement les variantes d'un même message, et ne garde plus un ancien iframe au-dessus d'un nouveau modèle.

**Parcours, coût et limites.** Natif et web/tunnel partagent ce routage frontend ; le moteur de transformation reste appelable en CLI, sans parité automatique avec tous les orchestrateurs historiques. Une reconstruction conditionnée peut changer la topologie et coûte une génération complète : elle préserve une filiation et une référence visuelle, pas l'identité de chaque sommet. Le rigging d'un personnage et le mouvement d'une scène composite demandent toujours une validation anatomique, de contact et de collision. Aucune pose particulière n'est ajoutée comme exception ni comme animation prédéfinie.

**Validation exécutée.** 34 tests Python ciblés réussis et cinq scripts de régression JavaScript/TypeScript : pose statique sans skin, activation explicite du mouvement, modifications scène/texture, contexte anatomique d'origine, choix de la dernière livraison, animation réellement mesurée d'un objet sans skin, matrices avec rotation/reflet et conservation des refus géométriques lorsque le mouvement est différé. Un objet de test neutre a réellement produit une capture Blender 512 × 512 depuis son GLB (8 sommets, 12 triangles), utilisable comme référence. Ces tests n'établissent pas la qualité d'une nouvelle génération neurale ni la réussite de toutes les scènes. Compilation native et contrôle TypeScript réussis ; natif rechargé après constat d'absence de projets/travailleurs actifs, empreinte de l'exécutable actif vérifiée. Le bridge est conservé pour garder ses jobs terminés ; le tunnel sert la page et répond à la santé. Ces contrôles HTTP ne certifient pas les générations. Preuves privées dans `~/maintenance-aurora-2026-10-11/persistent-workspace/edit-reference-test/`, journaux de tests et de compilation dans le même dossier de maintenance.

### Conservation du natif, suivi silencieux et articulation du GLB existant — 15 octobre

**Observation sur le run réel `juan_bike_1792009366966`.** Trois rendus Blender du même tirage montrent une peau continue sur le brut, puis de grandes coutures après optimisation et projection faciale. Le brut contient 595 647 triangles ; l'optimisé et le facial en contiennent 297 808. Ce cas établit une dégradation de ces transformations, pas une qualité anatomique parfaite du brut. Une ancienne passe restait active depuis plus d'une heure, son dernier événement étant l'orientation dans `perfection_gate`. Le client cessait son suivi après douze minutes silencieuses puis oubliait l'ID du processus encore vivant. Après sauvegarde complète privée du run (324 294 122 octets), seul ce processus a été arrêté ; le brut a été rangé dans `modele/modele_couleurs.glb`, avec SHA-256 inchangé et reçu explicitement non validé. Aucun nouveau tirage neural n'est présenté comme la preuve de ce correctif.

**Contrat de conservation.** `--max-precision` conserve maintenant le natif même si la demande contient du mouvement. Une texture terminée évite la décimation ; la reprojection faciale devient une option explicite et ne retouche plus une texture déjà terminée. `perfection_gate.porte(..., preserve_native=True)` conserve géométrie, orientation et atlas, tout en produisant les preuves et le jugement ; un refus reste un refus. Le remplissage préalable et la dilatation postérieure respectent aussi cette conservation. Cela évite la perte démontrée, au prix du maintien d'un GLB plus dense, donc d'un coût mémoire/rendu supérieur. Les défauts intrinsèques, mains manquantes et surfaces non observées ne sont pas reconstruits magiquement par la conservation.

**Continuité.** Le sondage Python ne déduit plus un gel de la seule absence d'événement. Seule une réponse terminale efface le job persisté ; une échéance de suivi conserve son identifiant. Le sondage de reprise couvre aussi le natif, sans effacer l'identifiant pour une erreur d'authentification ou une page HTML de proxy. Le contrôleur encore vivant garde la main sur son interface ; la récupération après reconnexion vérifie la session complète du manifeste et recharge aussi les meshes produits mais refusés, avec leur statut d'échec. La bannière ne conseille plus de relancer une génération pour récupérer un calcul déjà actif. L'interface affiche la véritable erreur du moteur. Une fin frontend `failed`, comme `stopped`, attend l'inactivité des travailleurs avant de libérer l'admission ; son bail reste renouvelé pendant cette attente. Un navigateur fermé n'est toujours pas un ordonnanceur autonome. La continuité du pilote frontend repose sur l'espace persistant décrit en section 4 ; la conservation du job empêche le rejeu implicite, sans promettre qu'un simple rechargement reconstruise toute la chaîne JavaScript en mémoire.

**Interprétation et articulation.** `threeDRelation.ts` fait interpréter la relation au projet par le modèle d'analyse actif, avec les demandes brutes de l'utilisateur et priorité au dernier changement. Les messages 3D marquent les changements de sujet pour éviter de réinjecter un ancien projet. Le contexte reste borné par le stockage des conversations (60 messages) ; aucune mémoire illimitée n'est affirmée. Un changement purement articulaire, sans nouveau fichier joint, réutilise le GLB existant au lieu de reconstruire une autre figurine. Le bouton Animation commence désactivé ; activé, il demande des canaux temporels. `--defer-motion` laisse l'interface propriétaire de cette étape, sans seconde animation de personnage issue du catalogue historique.

`semantic_animation.py` propose puis compile des pistes locales déclaratives sur les articulations réellement influentes du GLB, sans catalogue de positions/actions. Validation des cibles, temps, valeurs finies et déformation de sommets pondérés ; interpolation quaternion correspondant aux canaux glTF ; revue sémantique dans un contexte séparé à partir des trajectoires calculées ; révisions limitées avec motifs conservés. Les contrôles numériques ne prouvent ni pose voulue, ni équilibre, ni absence de collision ; le jugement linguistique ne constitue pas une simulation physique. `physical_validation=false` est conservé dans le rapport. Un plan invalide ne devient pas une marche arbitraire. Source initiale conservée, version dérivée distincte, dossier de livraison et reçu durable permettent sa récupération.

**Liaison du squelette.** L'essai du bridge Blender sur ce vrai GLB a révélé des exports annoncés réussis malgré une peau orpheline ou sans poids. Le mode objet et la sélection sont rétablis avant liaison ; les transformations du métarig sont appliquées avant génération pour ne pas décaler les os hors du corps. Le squelette humain complet inclut les doigts. `rig_skin_binding.py` mesure la couverture ; si la chaleur osseuse échoue, il calcule sur une copie soudée/simplifiée, éventuellement refermée, puis ne transfère que les poids au maillage original. Une couverture insuffisante reste un échec. La couverture est nécessaire, pas une preuve anatomique. Le rig seul n'ajoute plus de respiration prédéfinie et évite la quantification Draco. Sur le premier rig lié de cet essai, les 595 647 triangles et les octets des images de texture sont préservés ; l'inspection suivante a néanmoins révélé un placement anatomique incorrect, corrigé avant de poursuivre les essais. Cette distinction interdit d'utiliser la seule conservation des textures comme certification du rig.

**Parcours et validation.** Conservation/livraison : producteur Python commun au natif, web/tunnel et appels CLI. Relation conversationnelle et réutilisation : interface standard partagée ; le script articulaire est également appelable en CLI avec `--input`, `--output` ou `--run-root/--run-id`, `--prompt`, `--model`, `--mode`. Le routage automatique de tous les parcours historiques du CLI et les animations non squelettiques ne sont pas unifiés par cette évolution. L'essai réel du modèle configuré `qwen3-coder:30b` rattache « dans la position assise » à l'elfe et sépare un nouveau camion ; ce corpus de trois demandes ne garantit pas une compréhension universelle. Les tests ciblés vérifient un vrai GLB pondéré, des pistes simultanées, les échecs sans destruction, le reçu, la reprise de suivi et l'admission. Les preuves détaillées de ce diagnostic restent privées dans `~/maintenance-aurora-2026-10-11/persistent-workspace/`. L'essai complet sur le GLB réel n'est pas validé : les premiers plans ont été rejetés pour mouvement absent ou posture incomplète ; une passe ultérieure a reçu du service de modèle `llm_call_failed / Operation not allowed`. Cette réponse n'établit pas une censure de l'image et n'autorise pas à prétendre que la posture assise complète a été obtenue. Les erreurs du modèle sont remontées comme telles, sans les confondre avec un maillage absent. Critère restant pour une certification de mouvement : inspection visuelle du résultat réel, contraintes de contact/collision et validation du prompt, sans assimiler la revue du modèle à ces preuves.

### Résultat JSON complet, couleurs et livraison après échec de validation — 14 octobre

Preuve sur le journal réel de `juan_bike_1791989371243`, après fin du calcul : le serveur émettait du JSON indenté, tandis que `ModelView.parseLastJsonLine` lisait chaque ligne séparément et retenait une chaîne interne au lieu du résultat. L'ancien parseur n'obtenait ni `final_mesh` ni `livraison` ; le nouveau parseur lit les objets complets, y compris chaînes échappées et audits imbriqués. Sur ce même journal, il retrouve `ok=true` et un fichier final existant. Ce test rétrospectif ne signifie pas que ce run a été produit par le code corrigé, ni que son contenu satisfait le prompt. Le GLB couleurs conservé mesure 88 744 404 octets et porte une texture de couleur ; sa variante géométrique ne porte ni texture de couleur ni `COLOR_0`. Aucun de ces fichiers réels n'est modifié pour le diagnostic. La preuve JSON reste dans le dossier privé de maintenance.

Le producteur écrit désormais son résultat final compact ; l'interface supporte aussi les sorties anciennes indentées. Elle vérifie les chemins canoniques `modele/modele_couleurs.glb` et `mouvement/mouvement_couleurs.glb`, puis rétablit le chemin de référence déplacé par le rangement. Les erreurs Python conservent leur stdout structuré au lieu de perdre les chemins des fichiers produits. Un GLB produit après échec qualité est rangé dans `modele/`, lié au run et exposé comme résultat non validé, avec son erreur d'origine : il n'est ni caché derrière « aucun mesh », ni promu en réussite. La conservation vérifie format GLB, taille déclarée, présence de positions et de primitives surfaciques ; elle ne certifie pas la qualité géométrique. Les sources extérieures au run ne sont pas déplacées. Les essais archivés conservent leurs GLB et leurs noms propres avant purge, au prix d'espace disque temporaire supplémentaire.

La détection couleur ignorait `COLOR_0` ; elle reconnaît maintenant les couleurs par sommet et évite de les traiter comme une absence d'albédo. Le viewer conserve `vertexColors`, les cartes couleur/normales/rugosité/métallicité/émission et les propriétés alpha lors d'une conversion vers un matériau physique. La variante géométrique retire explicitement `COLOR_0` sans modifier le GLB couleurs. Si le mesh natif n'a réellement aucune couleur, la reprojection de la référence n'est plus sautée au seul motif qu'il s'agit d'un personnage ou d'un mesh natif ; le contrôle de dégradation de cette projection reste appliqué. Cela n'invente pas une texture observée pour les surfaces absentes de la photo.

Les consignes de référence et de rendu interdisent les textes, légendes, signatures, logos et mentions d'impression non explicitement demandés. Une inscription dans un exemple externe n'est pas une demande de l'utilisateur ; aucun nom de marque particulier n'est codé comme exception. La vérification visuelle distingue texte non demandé, région masquée/floutée non demandée et contradiction de tenue, couleur, pose ou exclusion. Les métadonnées d'une recherche ne peuvent plus annuler une appréciation visuelle négative. Après corrections de référence, une violation concrète signalée conserve son image pour inspection et reste une erreur explicite, au lieu de supposer qu'une future peinture réparera la demande. Un jugement visuel indisponible reste distinct d'une inspection positive ; le recours historique à des métadonnées seules est limité à l'absence de jugement et n'est pas une preuve visuelle. Ces contrôles détectent des écarts estimés par un modèle ; ils ne prouvent pas l'existence d'une censure, ni une compréhension universelle.

Parcours concernés : producteur Python commun au CLI et à l'app, lecture/rendu dans l'app native et web/tunnel. Le CLI conserve son rejet d'une mission non validée ; la présence d'une prévisualisation n'autorise pas une livraison déclarée conforme. Le coût du parseur est linéaire en taille de journal ; la conservation d'un échec écrit le rangement et une variante géométrique, sans nouvelle inférence. La vérification des inscriptions et exclusions réutilise le jugement visuel existant, sans appel de modèle supplémentaire. Critères exécutés : seize tests Python livraison/génération/projection/reçu, tests du vrai parseur TypeScript, garde de référence à 99/100 malgré un défaut explicite, vrais matériaux Three.js et graphe FLUX conditionné ; contrôle TypeScript et compilation native réussis. L'interface web compilée retrouve le résultat du run réel depuis une session de test, sans aucun appel de calcul Python ; ce test ne modifie pas les préférences de la fenêtre native. Activation après contrôle d'inactivité : seul le binaire natif est rechargé, le bridge et ses deux jobs terminés restent disponibles. Les défauts esthétiques et la précision des mains d'une nouvelle génération doivent encore être examinés sur son rendu réel.

Continuité supplémentaire : le reçu terminal était tenté sous `work/` alors que le modèle rangé se trouvait dans `modele/`, hors de cette racine autorisée ; cette écriture échouait. Il est maintenant émis à la racine dédiée du run, lie les octets produits même lorsque la validation échoue, et conserve un statut `failed` pour ces sorties. Le test exécute le vrai bloc d'écriture terminale et vérifie le hash du GLB organisé. Au chargement d'une conversation sans modèle dans son historique, l'app cherche ses propres runs, confirme l'identifiant de session complet dans le manifeste (pas seulement son préfixe de dossier), puis retrouve reçu ou journal terminal et le GLB existant, sans calcul. Les alias, chemins extérieurs et autres sessions sont écartés. Le test sur le dossier réel `juan_bike_1791989371243` retrouve son résultat sans relancer le moteur ; l'interface le présente comme résultat existant dont la fidélité reste à inspecter. La reconnexion aux jobs couvre aussi `model_ia`, et utilise le même parseur complet pour les anciens journaux.

### Projection faciale neutre, exclusions de tenue et suppression cohérente — 14 octobre

La capture utilisateur du fichier `juan_bike_1791985346077_face.glb` montre des contours sombres et des régions irrégulières. Le fichier n'est plus dans le dossier de sorties examiné ; la capture ne permet pas de distinguer seule trous réels, artefacts de texture et normales. Un défaut numérique est toutefois reproduit dans `face_refine.py` : l'exposant des poids produit des valeurs inférieures au plancher 1e-6 du dénominateur. Un échantillon neutre encodé à 0,5 devient alors un delta négatif (−0,19 pour un poids de vue 0,03), créant un assombrissement artificiel aux faibles couvertures. Le décodeur normalise désormais tout poids strictement positif sans ce biais ; une couverture nulle reste neutre. Les tests exécutent la fonction réellement embarquée dans le script Blender et vérifient neutralité, détails signés, absence de NaN. Ils ne constituent pas un nouveau bake Blender ni une preuve de réparation de toutes les fissures de la capture.

Les ajouts d'identité imposaient encore de faire correspondre le costume à la référence et de créer des zones de vêtements même lorsque l'utilisateur les excluait. Ces consignes sont remplacées par la conservation de l'identité sous réserve des changements explicites ; aucune tenue ni accessoire ne doit être inventé pour remplir une zone de matériau. Le distillateur de tâches transmet aussi la priorité des exclusions, du périmètre et de la pose. Pour les personnages, toutes les mains visibles doivent être résolues selon l'anatomie demandée, sans cacher le défaut ni prétendre vérifier une structure invisible. Aucun filtre de censure n'a été identifié dans les chemins 3D examinés ; les biais appris des modèles et la fidélité de la référence produite restent distincts de ces consignes corrigées. Une précision anatomique maximale n'est pas déduite d'une simple modification de prompt.

Après arrêt confirmé, le nettoyeur enlève le run dédié, puis tente seulement `rmdir` sur son parent : le dossier de conversation disparaît s'il est vide, les autres runs et fichiers restent intacts. `conversationRemoved` relie cette preuve à la suppression de la session capturée au démarrage, sans dépendre de la session sélectionnée ultérieurement. Le cache d'historique hérité est mis à jour avec la session de remplacement. Le viewer perd ses chemins de référence et de maillage supprimés. Les historiques existants comportant des fichiers générés sont aussi vérifiés à l'ouverture du module via `POST /api/python/conversation-state`, soumis aux autorisations Python : une session n'est retirée que si tous ses dossiers connus sont confirmés absents. Réponse inconnue, stockage indisponible, lien symbolique ou erreur réseau conservent l'historique ; les sessions sans sortie connue restent des brouillons, pas des déchets supposés.

Compromis : la normalisation corrige le biais sans charger de modèle supplémentaire ; la vérification d'historique ajoute une requête groupée de 50 chemins au maximum. Critères exécutés : quatorze tests Python projection/annulation/normales/exclusions, dont un véritable processus arrêté, parent vide supprimé, autre fichier préservé et absence non inférée d'un stockage indisponible. Le test du store Zustand réel vérifie sessions, cache hérité et persistance avec un stockage de test ; contrôle TypeScript et compilation native réussis. Activation locale après vérification d’absence de projets et de travailleurs actifs : bridge et binaire natif rechargés ; la route de présence confirme un dossier manquant et conserve le verdict inconnu pour un chemin extérieur. Le tunnel répond après activation. Une nouvelle génération, son anatomie et sa conformité visuelle doivent être inspectées séparément, sans présenter ces tests comme une certification de résultat esthétique.

### Réconciliation automatique des réservations et accès aux projets pendant les effets — 14 octobre

Problème observé : le ticket `mis_e840eaeb341e4416` attendait derrière `mis_60cd685abe3a40d2`, dont le bail frontend était expiré. Le statut affiché devenait `interrupted`, mais la ligne SQL restait `running` et occupait indéfiniment la capacité. Les admissions et `POST /api/projects/reconcile`, soumis à la même autorisation que les projets, vérifient maintenant l'absence de jobs Python, de processus Python détachés dans `python-services` et de tâches ComfyUI avant de fermer les réservations frontend expirées en `stopped`. Une erreur de vérification conserve la réservation ; aucun succès ni rejeu n'est inventé. La transaction revérifie le bail, conserve l'événement explicatif, et ne touche ni les demandes en attente, ni les baux vivants, ni les missions du daemon, ni les fichiers existants. La fermeture du ticket ne certifie pas la qualité des sorties et ne remplace pas le nettoyage ciblé après un arrêt explicite. Un processus extérieur non couvert par ce contrôleur conserve ses propres obligations de vérification.

Activation observée : le bridge seul est rechargé, sans fermer le contrôleur natif de la demande en attente. La vérification locale libère `mis_60cd685abe3a40d2` ; `mis_e840eaeb341e4416` passe en cours sans recréer la demande. Cette transition d'admission n'est pas une preuve de génération terminée. Le panneau des projets déclenche aussi la réconciliation pendant ses rafraîchissements autorisés. Le scan et la requête ComfyUI ne sont faits que lorsqu'une réservation frontend expirée existe ; le compromis est une latence de diagnostic bornée par la requête ComfyUI plutôt qu'une libération sans preuve.

L'effet de génération recouvrait le panneau des projets (z-index 99999 contre 10000). Un bouton « Projets et file d’attente » est désormais disponible dans les effets de tous les modules ; le dialogue passe au-dessus de l'animation. Les boutons projets/arrêt restent distincts et tactiles sur mobile. L'interface compilée est servie en local et sur le tunnel ; le binaire natif est reconstruit, mais la fenêtre déjà en génération est conservée et prendra ces changements au prochain chargement. Aucun rechargement forcé de son calcul n'est effectué.

Les exclusions courtes commençant par « sans », « without », « pas de » ou « no » conservent les exigences du sujet précédent, sauf une demande de préservation comme « sans changer ». Un nouveau sujet explicite ne reçoit pas cet historique. Une continuation peut réutiliser la référence de session et les modifications de pose, tenue, exclusions ou décor la retouchent avec conditionnement image, comme une photo jointe. Le prompt de rendu reçoit la demande complète et rappelle en dernière priorité les instructions explicites actuelles : les détails exclus de la référence ou du sujet habituel ne doivent pas réapparaître. Ces règles et l'ancrage lexical sont des aides au moteur, pas une garantie sémantique universelle.

Validation : vingt-et-un tests Python projets/exclusions/normales/plis, dont travailleurs encore actifs, déblocage après leur sortie, bail changé entre vérification et transaction, préservation des missions du daemon et des fichiers. Tests TypeScript de continuité, négation, conditionnement FLUX et annulation ; contrôle `tsc --noEmit` et build natif. Le contrôle TypeScript indépendant a relevé des usages de `Array.at` incompatibles avec la cible et un rôle de message trop large ; ils sont corrigés. Essai Playwright sur l'interface compilée, Desktop Chrome et Pixel 7 : ouverture/fermeture du panneau au-dessus de l'effet et absence de recouvrement des deux boutons ; les projets de cet essai sont des fixtures. La qualité visuelle et la fidélité de la nouvelle génération réelle restent à inspecter séparément.

### Modifications de la référence, contrôle réel de la demande et plis — 14 octobre

Observation locale sur le run `juan_bike_1791969251492` : le journal annonce la conservation de la texture, puis applique malgré cela la passe générale de plastique clair, avec 13 097 512 pixels de chroma modifiés et 19 451 094 éclaircis. Cette passe n’est plus activée automatiquement par la qualité maximale ; l’albédo reste celui produit par le moteur et ses traitements par régions. L’outil spécialisé demeure explicitement utilisable via `AURORA_LIGHT_PLASTIC_PRECISION`, sans nouveau réglage utilisateur dans l’interface. Un essai Taubin sur copie du GLB source détecte 3 084 triangles tournés/écrasés par le lissage ; le candidat n’est pas exporté, le source reste inchangé. La mesure détecte une dégradation locale d’orientation, pas toutes les auto-intersections ni toutes les causes possibles d’une fissure.

Le parcours app natif/web pouvait verrouiller une photo fournie même quand la demande changeait pose, tenue ou éléments présents. Pour les modifications explicites, FLUX reçoit maintenant la photo par `LoadImage → ImageScaleToTotalPixels → VAEEncode → ReferenceLatent` sur les conditionnements positif et négatif, avec conservation de l’identité et priorité aux changements demandés. Les nœuds sont disponibles sur le ComfyUI local ; la taille de référence est limitée à 1,5 mégapixel en conservant son ratio pour contenir la mémoire d’encodage. La reconstruction prend la référence éditée sans lui mélanger les photos initiales non éditées ; les essais de correction conservent le même conditionnement photo. Les appels de synthèse multivue qui fournissaient un seed ignoré utilisent aussi ce conditionnement. Les originaux sont conservés ; l’édition n’est pas une nouvelle génération purement textuelle. Ce parcours conditionné n’est pas encore une preuve de réussite de chaque édition ni une unification de l’édition photo depuis tout CLI.

La description visuelle n’a plus une limite arbitraire de 120 mots qui poussait à oublier des clauses, ni une vue trois-quarts obligatoire face à une pose/vue explicite. Les exclusions et le périmètre (« entièrement », corps complet, tenue, accessoires) doivent primer sur les attributs du sujet de base. Le comparateur demande ces vérifications séparément : un beau modèle fidèle à une référence non conforme ne valide pas la demande. Une référence ne peut plus remplacer un screenshot 3D manquant ; les images sont encodées par blocs plutôt que par un appel JavaScript de plusieurs millions d’arguments, susceptible de provoquer un échec silencieux. Même une réponse vision à 99/100 et `passed=true` ne passe pas si elle signale des détails manquants ou des artefacts. Les corrections de référence expriment les écarts à résoudre et les éléments à retirer, au lieu de demander de « montrer » indistinctement tous les éléments mentionnés dans les erreurs.

Les expandeurs de scène Python et TypeScript écartent les mentions explicitement exclues dans la même clause au lieu de les transformer en géométrie obligatoire. Les demandes d’objets autonomes restent en mode scène, même pour un personnage, sans remplacement automatique par un effet de surface. Cette heuristique de portée des clauses ne prétend pas résoudre toutes les négations de langue naturelle.

Validation : dix-huit tests Python (exclusions, normales, plis, génération, livraison), tests du vrai code TypeScript transpilé (image de 2 Mo encodée correctement, référence jamais jugée comme modèle, refus de validation contradictoire, graphe FLUX conditionné), et compilation native. Les permissions créatives ne sont pas réduites. L’historique natif de la session est retrouvé en lecture seule : trois demandes du même sujet, la première portant le périmètre complet, les suivantes très courtes. La continuité ne dépend plus de deux mots longs communs : un même ancrage de sujet conserve les exigences utilisateur, sans reprendre les interprétations de l’assistant ; une autre entité démarre sans ce contexte. L’ancrage lexical est une heuristique, pas une compréhension universelle. Les nouvelles modifications explicites prennent priorité et la demande résolue est transmise au moteur et à la comparaison ; `effective_request` et l’état de fidélité figurent dans le manifeste final. Aucun détail de pose absent des instructions ou de la référence n’est inventé comme exigence de l’utilisateur. Aucun verdict de fidélité complète ni de réparation esthétique du modèle existant n’est affirmé sur ces seules preuves.

### Sujet actuel, fichiers de livraison et contrôles de fenêtre — 14 octobre

Le client de reprise Python comparait seulement la clé de module : une commande terminée pouvait livrer son ancien résultat à une demande différente. Il compare maintenant une empreinte SHA-256 de `[scriptPath,args]` avec celle stockée par le bridge ; une ancienne commande terminée différente n’est pas réutilisée, et un travail différent encore actif n’est pas dupliqué. L’identité porte sur la commande, pas une certification de fidélité sémantique. Autre cause corrigée : les mots génériques « fais », « maintenant » et « avec un/une/des » ne suffisent plus à hériter de l’ancien objet et de sa référence. Les consignes visuelles imposent que les modifications explicites de couleur, forme ou style priment sur la description du produit de base ; aucun sujet d’exemple n’est ajouté comme exception. Une nouvelle génération complète doit encore être inspectée pour confirmer sa fidélité.

Le moteur principal écrit ses intermédiaires dans `work/`, puis la livraison range les GLB dans `modele/`, la référence dans `reference/` et les planches de présentation dans `apercus/`. Le viewer automatique se ferme lors de l’arrêt et vérifie le signal avant de s’ouvrir après le retour du runtime ; son chemin de repli doit être un GLB du run courant. Aucun nettoyage arbitraire des anciennes textures externes n’est effectué. Le contrat de séparation est testé avec un vrai GLB et des fichiers de référence/aperçu. Le chemin pipeline reconnaît un `work/` dédié dont le parent est le run courant pour organiser à la bonne racine.

La configuration native rétablit les décorations du gestionnaire de fenêtres, une fenêtre opaque redimensionnable, réductible, agrandissable et fermable, avec taille minimale 640×480. Les boutons système restent hors des panneaux de l’agent en mode fenêtré ; les autorisations Tauri explicites pour réduction, agrandissement, fermeture, plein écran et déplacement complètent les permissions par défaut. Compilation TypeScript/Vite et Tauri release réussie ; bridge et nouveau binaire natif sont relancés après contrôle d’absence de génération active. Les comportements GUI sur Windows/macOS et la précision de nouvelles générations ne sont pas déduits de cette compilation Linux. Les originaux des générations précédentes sont préservés.

Validation : quatorze tests Python livraison/annulation/génération ; client Python réel transpilé annulé avant ou pendant spawn, et refus de réutilisation d’une commande terminée d’un autre sujet. Cette correction réduit des causes prouvées de substitution ; elle ne prouve pas qu’un modèle génératif exécutera parfaitement toute variante imaginaire.

### Arrêt terminal dans la file et version native effectivement déployée — 14 octobre

Le ticket frontend restait actif tant que le runtime n’avait pas terminé tout son `finally`, notamment un chargement/nettoyage asynchrone. L’ancienne version native ouverte sur le PC n’incorporait pas non plus les corrections web publiées entre-temps. Le client d’admission observe maintenant directement le signal d’annulation : il clôture le ticket avec `stopped` et partage une seule promesse de clôture avec la fin tardive du runtime, empêchant cette dernière d’écraser l’arrêt par une erreur ou une réussite. La route de clôture accepte `stopped`, vérifie l’exécutant, refuse une clôture contradictoire et conserve une réponse idempotente. En production, une libération d’arrêt est refusée avec `workers_stopping` tant qu’un worker Python associé au runtime global ou une tâche ComfyUI est encore actif ; le client réessaie jusqu’à confirmation sans annoncer une place libérée prématurément. Si le PC est inaccessible, la clôture reste non confirmée.

La liste des projets montre par défaut uniquement les états `queued`, `planning`, `running`, `stopping` ; les tickets arrêtés et autres états terminaux sont consultables par « Voir l’historique ». Le ticket réel `mis_92313f613e864ce9`, explicitement arrêté par l’utilisateur et vérifié sans job Python ni rendu ComfyUI actif, est marqué `stopped` sans rejeu. Son événement d’arrêt reste conservé. Le bridge et la nouvelle application Tauri compilée sont relancés après vérification d’absence de projets actifs ; le daemon, les modèles et les données sont conservés. Ce déploiement Linux natif est distinct d’un test simulé sous les trois OS.

Validation : quatorze tests Python projets/annulation, test du client réel transpilé montrant la clôture dès le signal d’arrêt et son unicité au retour tardif ; compilation TypeScript/Vite et Tauri release réussie. Essai authentifié réel via le tunnel : un ticket en cours est arrêté, son suivant jusque-là en attente obtient immédiatement la place, puis les deux tickets sont arrêtés et absents des projets actifs. Les sous-processus moteurs et leurs fichiers sont couverts séparément par le contrat d’annulation Python ; les entrées d’historique ne sont pas supprimées et ne comptent plus comme du travail actif.

### Réservation interrompue et action réelle visible — 14 octobre

Diagnostic réel : `mis_92313f613e864ce9` est restée en file derrière `mis_79a0bfce30234a56`, réservation frontend 3D dont le bail avait expiré la veille. Le garde de sérialisation conservait volontairement cette réservation après perte du contrôleur pour empêcher le rejeu d’un résultat inconnu. Ce choix protégeait les effets mais sans diagnostic visible l’utilisateur ne voyait que « analyse » et aucun dossier. Après vérification locale (aucun job Python actif, aucune entrée ComfyUI et aucun processus de reconstruction), l’ancienne réservation est close en échec avec un événement expliquant les preuves ; sa génération n’est pas rejouée et ses fichiers ne sont pas modifiés. La demande actuelle passe effectivement en cours. Cette résolution était ciblée ; la réconciliation automatique ajoutée ensuite ne libère les réservations expirées qu’après vérification des travailleurs, car une inférence peut continuer après le départ du téléphone.

Prévention : le signal d’arrêt 3D est aussi transmis à l’admission runtime, avec annulation de son ticket s’il attend encore. La remontée d’échec conserve la possibilité de libérer la réservation après annulation. Le serveur expose dans `scheduling.blockers` l’identifiant, le titre, l’état et l’âge des projets qui précèdent. Le client montre une réservation interrompue comme un blocage à vérifier, ou la position réelle et le nombre de projets précédents. Les détails de préparation du runtime sont remontés au panneau 3D avant que son moteur ou son dossier n’existent. Le panneau d’effets montre les trois derniers événements réels ; pour la 3D, aucun pourcentage ne progresse seulement parce que du temps s’écoule. Sans mesure transmise, il indique « progression non mesurée ». Les pourcentages reçus restent les indications des producteurs, pas une estimation certifiée du travail restant.

Validation : neuf tests API/projets, dont le blocage conservé après expiration avec son identifiant et son état, test du client réel transpilé (attente bloquée expliquée, annulation d’un ticket sans rejeu, libération après abort), banc Forge et compilation TypeScript/Vite. La demande courante est laissée active ; pas de redémarrage du daemon ni de lancement d’une seconde génération pour le diagnostic. Les changements d’interface prennent effet au prochain chargement ; aucune page active n’est forcée à se recharger.

### Arrêt explicite et suppression du run incomplet — 13 octobre

Le bouton 3D annulait la clé `model` alors que le moteur principal utilisait `model_ia`. Il libérait aussi la réservation de l’interface avant que la chaîne asynchrone sorte, et le worker serveur ne reconnaissait l’annulation finale que pour les jobs vidéo. Corrections : signal d’annulation commun aux appels Python du parcours 3D, identification des deux clés, garde de démarrage/étapes et réservation jusqu’à sortie/nettoyage ; l’appel annulable passe par les jobs du bridge y compris depuis Tauri. Un bridge ancien sans route asynchrone est refusé plutôt que de lancer une commande synchrone impossible à annuler. Une annulation arrivée pendant la création du job est transmise dès réception de son identifiant. Le worker conserve `cancelled` au lieu de l’écraser par `done`, et traite les annulations avant lancement, pendant l’attente GPU et lors de la finalisation. Les groupes POSIX sont arrêtés ; Windows utilise `taskkill /T /F` pendant que le parent identifie encore son arbre.

Le dossier explicitement abandonné `output/3d/conversations/<conversation>/juan_bike_<timestamp>` est supprimé après sortie des processus. Le chemin doit être confiné, sans traversée ni lien vers l’extérieur, et associé aux arguments du job. La route `POST /api/python/cleanup-run`, protégée comme les autres routes Python, refuse la suppression tant que les workers associés ne sont pas terminés. Le client attend la confirmation du nettoyage ; un PC inaccessible ou une suppression refusée sont signalés, jamais présentés comme une suppression réussie. Les autres runs, sources importées, poids et caches partagés ne sont pas effacés. Les demandes FLUX lancées par les helpers du viewer sont annulées par identifiant dans la file et via l’interruption ciblée prise en charge par le serveur ComfyUI local ; aucun arrêt global de sa file n’est ajouté.

Preuves : un vrai sous-processus Python dormant est arrêté puis le worker est rejoint ; son état reste annulé et le dossier partiel disparaît, le script source restant présent. Autres tests : annulation avant spawn, confinement et refus des liens, client Python réel transpilé annulé avant lancement ou pendant la réponse de création sans rejeu ; treize tests Python ciblés passent, vérification TypeScript/Vite réussie. Le test client est ajouté à la matrice navigateur multi-OS. Ces cas ne constituent pas encore un test physique d’arrêt de chaque moteur lourd ni une preuve d’effacement des caches partagés. La mission active du daemon est préservée pendant la préparation de cette correction. Après publication `0cacc6a`, le bridge seul est rechargé en l’absence de jobs Python, sans arrêt du daemon. Essai HTTP authentifié réel via le tunnel : tâche `a3b3a9f13c5943a8`, création d’un fichier partiel, annulation, puis lecture de l’état terminal `cancelled`, `cleanup.removed=true` et confirmation de l’absence du dossier sur disque. Le script temporaire de test est retiré.

### Qualité des surfaces et continuité des reflets — correction du 13 octobre

Trois défauts du parcours non natif sont corrigés : l’optimisation texturée repartait de `rescue["final_mesh"]` au lieu du résultat courant lissé ; le lissage déplaçait ensemble les doublons UV mais recalculait leurs normales séparément, produisant des cassures spéculaires ; la décimation reconstruisait un matériau non métallique de rugosité 0,85, perdant le matériau PBR fourni. L’optimisation reçoit maintenant le maillage courant ; Taubin transfère les normales calculées sur la topologie soudée vers les sommets UV originaux et les exporte explicitement en GLB ; la décimation copie le matériau fourni, ses cartes et facteurs. Les originaux ne sont pas réécrits. Ce choix conserve les reflets définis par le matériau plutôt que de les masquer par une rugosité uniforme.

Validation : trois tests géométriques/matériaux, dont une sphère entièrement séparée en îlots UV exportée et rechargée avec des normales unitaires identiques aux sommets coïncidents, sans changement des faces, UV, texture et facteur métallique ; treize tests ciblés avec la génération passent. Essai sur copie de la loutre existante : source GLB de 127 395 560 octets, 2 908 919 sommets ; lissage terminé, matériau texturé conservé, déplacement moyen mesuré de 0,000434 dans les unités du fichier. La copie reste privée et ne remplace pas le livrable original ; aucune amélioration esthétique de son visage n’est déduite de ce résultat numérique. Limites : ces preuves ne corrigent pas à elles seules un visage mal généré, une silhouette peu détaillée ou des éclairages peints dans l’albédo. Le chemin natif qui saute Taubin conserve son comportement. Le lissage Taubin déplace la géométrie et n’est pas une calibration dimensionnelle de pièces mécaniques ; aucun lissage global n’est ajouté aux viewers ni aux pièces CAD. Une validation visuelle d’une nouvelle génération reste nécessaire.

### 7.5.1 Contrôle continu d’insertion des pièces réelles

Implémentation : `application/engineering_insertion.py`, outil `application/python-services/engineering_insertion_path.py`, endpoint propriétaire `POST /api/3d/design/<id>/insertion`, et action du viewer « Vérifier l’insertion de la pièce inspectée ». Aucun paramètre de projet ou cinématique préfabriquée n’est ajouté au formulaire utilisateur.

Le viewer en ligne est servi par le logiciel via `/api/3d/design/<id>/viewer/`, avec contrôle du propriétaire et des artefacts ; il ne dépend plus de la copie HTML ancienne du dossier. Les projets livrés bénéficient ainsi du contrôle d’insertion sans modifier leur ZIP, leurs sources ni leurs preuves. Les assets logiciels viennent du répertoire de confiance et les fichiers de données restent confinés au projet ; les scripts de conception ne sont pas exposés par ce viewer. Les anciens chemins restent compatibles avec le viewer exporté.

Le contrôleur charge les STL du dossier, vérifie volumes fermés, vertices finis, transformations rigides et références confinées. Il calcule l’enveloppe convexe des sommets assemblés et translatés. Pour toute translation intermédiaire, chaque sommet est un segment entre ces extrémités ; la pièce est donc contenue dans cette enveloppe. L’intersection volumique Manifold porte sur les obstacles réels. Le calcul utilise `Mesh64` en double précision et un repère temporaire situé sur la pièce mobile, sans changer les placements archivés ni la direction mondiale. Le seuil de pénétration déclaré est `1e-5 mm³`, avec un budget de tolérance linéaire du backend de `1e-6 mm` ; dépasser ce budget donne un résultat indéterminé à affiner, pas un chemin libre ni une impossibilité physique. Un solide devenu vide ou un statut backend erroné est refusé. Le repère de calcul est conservé dans la preuve ; les contacts ne sont pas des preuves d’ajustement imprimé.

Si l’enveloppe ne pénètre aucun obstacle après **tous** les lots, le chemin de translation est contrôlé continûment dans ce modèle. Si la pièce mobile est convexe, cette enveloppe est son volume balayé exact pour une translation droite ; une intersection positive donne un obstacle. Pour une pièce concave, l’intersection de l’enveloppe ne prouve pas celle de la pièce : le résultat reste `inconclusive`. Un solveur en erreur n’est jamais transformé en chemin libre. Les empreintes incluent fichiers, placements et translation ; l’agrégateur refuse un changement entre lots. Un dernier lot clair ne peut effacer l’obstacle rencontré dans un lot antérieur.

Pour les scènes comportant de nombreuses pièces, la mémoire ne retient pas tous les maillages simultanément : pièce mobile, enveloppe, obstacle courant et métadonnées de bornes. Le broad phase parcourt les pièces réelles, puis les intersections chargent les obstacles candidats. Le coût de parcours et des relectures reste proportionnel aux données ; aucun gain de latence sur une scène volumineuse non testée n’est annoncé. La géométrie et son hash sont calculés depuis les mêmes octets STL. Une identité d’assemblage commune interdit de comparer des directions obtenues avec des fichiers ou placements différents.

Les directions comparées viennent des axes et normales des plus grandes faces, jusqu’à 12 candidats ; le déplacement est calculé pour sortir du volume des pièces fourni. Le choix est le plus court **parmi les candidats confirmés**, pas un optimum global. La translation inverse donne le même trajet géométrique d’insertion. Cette vérification suppose les autres pièces au repos et présentes ; elle ne valide pas une séquence de montage, les fixations déjà posées, une rotation, l’accès d’un outil, la flexion d’un câble, les efforts ou le retrait matière. Les enveloppes de composants achetés supposées restent identifiées. La nomenclature et les blockers physiques ne sont pas supprimés par le succès de ce calcul.

Pour l’IA et le CLI : `python engineering_insertion_path.py --manifest project.json --part piece_01 --output insertion-proof.json`. Le manifeste définit la pièce réelle : `piece_01` n’est que la syntaxe d’un ID de fichier, pas un modèle de projet. L’outil conserve tous les candidats, leurs raisons, hashes et preuve retenue ; inclure ce JSON dans `source_assets` du dossier de fabrication. L’API et le viewer traitent les obstacles par lots de 32. Réviser les interfaces, la décomposition ou l’ordre de montage lorsqu’aucune direction n’est confirmée ; ne pas déduire une impossibilité physique de cette seule recherche bornée.

### 7.6 Voix

Frontend : `VoiceCopilotView`, overlays par skin et services vocaux. Backend : `routes/voice_bp_routes.py` et `python-services/voice_service.py`. Le STT configuré actuellement est faster-whisper large-v3-turbo ; le TTS principal est Kokoro-82M, avec des chemins et secours supplémentaires dans le service. Les anciennes mentions de Voxtral/Fish ne décrivent pas nécessairement le chemin actif.

Transcription, nettoyage de texte, prononciation française, synthèse, conversion audio et lipsync/Rhubarb sont des étapes distinctes. Mesurer délai de transcription, délai premier son, intelligibilité, prononciation et temps réel ; ne pas prendre un fichier audio créé pour une preuve de bonne restitution.

### 7.7 Academy / apprentissage et simulateur

Vues Academy/Learning et `services/learning/` : contenus, quiz, ressources, réponses vérifiables et parcours scolaires. `academicContentVerification.ts`, `learningResearch.ts` et `learningSemanticEval.ts` portent des contrôles différents. Les ressources externes doivent être datées ; un oracle de calcul ne certifie pas à lui seul la pédagogie.

Le simulateur possède ses services de calcul et des contraintes de reproductibilité. Préserver seed, pas de simulation et état de scène lors des optimisations ; la fréquence d’affichage ne doit pas remplacer le pas physique.

### 7.8 Cyber

Vues dédiées, `services/cyber/`, `python-services/cyber/`, prompts et outils. Les instructions de module conservées dans l’annexe définissent le périmètre pédagogique et les validations. Distinguer analyse, laboratoire local, exécution sur une cible autorisée et simple génération d’explications. La politique de permissions doit rester attachée à l’exécution effective.

### 7.9 Cowork, recherche, connecteurs, MCP

Vues Cowork, stores et services d’orchestration ; `routes/cowork_ext_bp_routes.py`, `cowork_file_bp_routes.py`, `connect_bp_routes.py`, `web_search_bp_routes.py` et `web_action_bp_routes.py`. Les fonctionnalités comprennent fichiers, extraction documentaire, recherche, navigateur, connecteurs et découvertes d’outils.

Un connecteur listé dans un catalogue n’est pas forcément authentifié ni opérationnel. Un MCP trouvé ne prouve pas qu’un outil a été exécuté. Le stub de contexte dans le daemon doit être distingué de la découverte réelle du bridge. Les mémoires partagées, profils de personnages UI et agents de développement sont trois mécanismes différents.

### 7.10 Vidéo et autres variantes historiques

Des constantes vidéo, routes cinéma, fonctions de rendu, modèles et modules d’entraînement subsistent. Cela ne prouve pas la présence d’un module Vidéo actif dans la navigation actuelle. Certains anciens documents `aurora-live/modules/` présentaient aussi Manga ou Vidéo comme surfaces principales ; ces descriptions sont archivées, pas reprises comme contrats actuels.

Les exports vidéo/animation peuvent rester des capacités de moteurs ou d’entraînement même lorsqu’une vue a été retirée. Avant de supprimer leur code, vérifier imports, API, campagnes, compatibilité des sessions et fonctions croisées.

<a id="bridge"></a>
## 8. Bridge et contrats HTTP

`bridge_server.py` initialise Flask, CORS, mesures de temps, chemins, découverte d’exécutables, authentification d’extension et proxies. Il enregistre les blueprints à la fin du point d’entrée et démarre en mode threaded sur 3001. Plusieurs blueprints importent des fonctions du bridge : les imports à froid et les chemins dérivés de `__file__` demandent une attention particulière après extraction de code.

| Famille de routes | Responsabilité |
|---|---|
| `cli_bp_routes.py` | Authentification CLI, sessions, permissions, agents, MCP, skills, connexions, missions et SSE |
| `vite_bp_routes.py` | Surface web, diagnostics et multiples outils/contrôles 3D ; groupe très large |
| `python_bp_routes.py`, `python_prog_bp_routes.py` | Exécution Python, jobs et progression |
| `cinema_bp_routes.py`, `voice_bp_routes.py` | Médias, animation et voix |
| `comfy_proxy_bp_routes.py`, `comfy_life_bp_routes.py` | Proxy et cycle de vie ComfyUI |
| `ollama_list_bp_routes.py`, `ollama_enh_bp_routes.py` | Inventaire et opérations Ollama |
| `asset_bp_routes.py`, `fs_bp_routes.py`, `upload_bp_routes.py` | Accès fichiers et assets, téléchargement entrant |
| `hardware_bp_routes.py`, `sysinfo_bp_routes.py`, `status_bp_routes.py` | Matériel, processus et état |
| `repo_bp_routes.py`, `cowork_file_bp_routes.py` | Workspaces, dépôt et fichiers Cowork |
| `connect_bp_routes.py`, `cowork_ext_bp_routes.py`, `ext_bp_routes.py` | Extension/connecteurs, extraction, intégration Cowork |
| `web_search_bp_routes.py`, `web_action_bp_routes.py` | Recherche et actions navigateur |
| `postgres_bp_routes.py`, `s3_bp_routes.py`, `iot_bp_routes.py` | Connecteurs de données et matériel |

Le registre complet des chemins statiques et handlers figure dans l’index. Ce registre n’est pas un schéma OpenAPI et n’exprime pas tous les payloads ni toutes les autorisations. Une proposition utile est de déclarer des schémas partagés, des limites explicites et un format d’erreur stable, puis de les vérifier depuis les trois surfaces.

Les journaux ne doivent pas contenir les en-têtes Bearer, mots de passe, contenus sensibles d’outils ou prompts complets par défaut. Le bus actuel journalise le message reçu : réduire et filtrer cette observabilité avant une exposition plus large.

<a id="missions"></a>
## 9. Missions, bus et mémoire

### 9.1 Parcours réel

```mermaid
sequenceDiagram
  participant C as CLI
  participant B as Bridge
  participant D as Daemon/bus 3002
  participant O as Ollama
  C->>B: POST /api/cli/mission/start + clé d’idempotence
  B->>B: Accepte une demande durable SQLite
  B->>D: mission.start (TCP JSON)
  C->>B: GET flux mission, Last-Event-ID
  D->>O: Planification et appels d’outils fondés sur l’objectif
  D->>D: Outils réels, contrôles et checkpoint
  D->>O: Revue de fin fondée sur les observations
  D-->>B: mission.event
  B-->>C: Événements SSE numérotés
  D-->>B: mission_complete, blocked, stopped ou error
  C->>B: Récupération des artefacts
```

La présence d’Ollama et d’un HTTP 200 de statut ne suffit pas si le daemon n’écoute pas, si l’IPC échoue ou si le flux terminal ne parvient pas au client.

### 9.2 Responsabilités

- `agi_core/bus.py` : pub/sub local et TCP JSON par ligne ; diffusion réseau aux clients, filtrage côté consommateur. Ce n’est pas une file durable ni un broker avec accusés de réception persistants.
- `aurora_agi_daemon.py` : initialise le cortex, abonne `mission.start/stop`, suit les tâches actives et annule sur demande.
- `consciousness.py` : mémoire, superviseur, traitement de requêtes ; analyse de fond facultative, interrompue pour les missions utilisateur. Ce nom historique ne démontre pas une conscience.
- `swarm.py` : contexte/historique/RAG puis boucle d'exécution unique. L'objectif original n'est plus remplacé par un plan présenté comme validé avant son exécution.
- `llm_gateway.py` : transport Ollama asynchrone, streaming contrôlé, options natives ou explicites, fragments regroupés, métriques effectivement retournées. Une fin de flux sans marque de fin n'est pas une réponse complète.
- `mission_agent.py` : objectif, plan, observations, critères, contrôles et revue de fin ; checkpoint avant les effets, arrêt des sous-processus, réutilisation de la connexion HTTP et contexte borné. Skills et rôles persistants sont chargés. Les workers utilisent une concurrence explicite (`AURORA_PARALLEL_WORKERS`) et ne dépassent pas les permissions du parent ; ils ne lancent pas récursivement d'autres workers.
- `mission_tools.py` : découverte/inspection de scripts sans exécution, outils de projet Python, arguments effectifs, lectures paginées, profil CSV, écritures atomiques conservant les octets, recherche et sources consultées avec empreinte, vérifications de fichiers/texte/JSON/commandes/sources et mesures du runtime. Une liste de liens de recherche n'est pas une source consultée.
- `mission_protocol.py` : schémas d'arguments communs au décodage et à l'exécuteur, outils proposés selon les permissions, critères exacts et vérifications ciblant les critères manquants. Ce contrat valide la forme, pas le raisonnement.
- `mission_store.py`, `application/mission_api.py` : journal SQLite commun au daemon et au bridge, événements dédupliqués, baux, clés d'idempotence, liste, état, SSE durable, arrêt, reprise et changement explicite de modèle pour le même objectif.
- `memory.py` : Chroma si disponible et copie SQLite persistante pour la recherche lexicale de repli. `AURORA_MEMORY_DIR` surcharge le chemin ; le `db_vector` existant est conservé, sinon les données utilisent le répertoire Aurora utilisateur. Un souvenir est une donnée, pas une instruction faisant autorité.
- `payload_manager.py`, `explorer.py` : aides au contexte et à l’exploration ; l’index fournit leurs points de définition.

### 9.3 Garanties et manques

Le journal est durable dans le répertoire de données Aurora, surcharge `AURORA_MISSION_DB`. Les événements SSE sont ordonnés et rejouables après le redémarrage du bridge. Les checkpoints enregistrent le but, le plan, les observations récentes, les critères, l'action en cours et la conversation bornée. Une reprise accorde un nouveau budget de tours et repart après le curseur du précédent événement terminal ; elle ne transforme pas une issue inconnue en succès. `watch`/`attach` suivent une mission sans la réexécuter.

Les missions terminées ont une rétention configurable (`AURORA_MISSION_RETENTION_SECONDS`, défaut 14 jours). Les snapshots de fichiers ont leur rétention propre. Le shell reste sans sandbox OS ; des outils externes et les anciens pipelines ont des contrats distincts. Les sessions de dialogue JSON ne sont pas une transaction SQLite commune avec chaque événement de mission. Les critères mécaniques ne prouvent pas à eux seuls la conformité sémantique : celle-ci demande une évaluation appropriée au domaine et des essais réels.

Paramètres explicites : `AURORA_MODEL_OPTIONS` (objet JSON d'options Ollama), `AURORA_DEFAULT_MODEL`, `AURORA_MISSION_MAX_STEPS` (128, 0 désactive cette borne), `AURORA_COMMAND_TIMEOUT`, `AURORA_STALL_ATTEMPTS`, `AURORA_PARALLEL_WORKERS`, `AURORA_CONCURRENT_MISSIONS`, `AURORA_TOOL_OUTPUT_CHARS`, `AURORA_CONTEXT_CHARS`. Ce sont des budgets et réglages, pas des mesures de qualité. `AURORA_BACKGROUND_ANALYSIS=1` active les diagnostics de fond facultatifs ; ils ne modifient pas automatiquement le code et n'effacent plus le journal de crash.

Sur la mémoire de conversation (`conversationMemory.ts`, couvert par les mesures 19/42/43) : le dédoublonnage compare le `contentHash` `kind::text` **byte-identique après `trim()`** — une variante de casse ou d’accent crée une entrée distincte, et c’est un choix documenté, pas un bug. `touch()` incrémente `usageCount` et pose `lastUsedAt` ; `removeMemory()` retire l’entrée et rééquilibre la fréquence documentaire ; le rappel pondère importance × BM25 avec rabais de fraîcheur (demi-vie 14 jours) et l’élagage respecte les entrées épinglées.

### 9.4 Résultats terminaux persistants et reprise sans nouvelle génération

`agi_core/operation_receipts.py` définit `aurora.operation-receipt.v1`, un contrat Python standard indépendant d’Ollama, Flask et du bus. Le producteur écrit résultat terminal explicite, ID d’opération, SHA-256 de la demande, empreinte du script producteur capturée avant le calcul, chemins confinés, tailles et SHA-256 des fichiers. L’empreinte du producteur porte sur le script appelé, pas sur tous ses imports, poids et nodes : l’identité complète du runtime reste une amélioration à réaliser. Le fichier est limité à 8 MiB. Écriture temporaire, flush/fsync, remplacement atomique, puis fsync du répertoire sur POSIX : pas de fichier JSON terminal à moitié remplacé. La tenue réelle d’une panne électrique dépend aussi du filesystem et du matériel. Ce mécanisme ne constitue pas une transaction globale entre SQLite, les fichiers et des moteurs externes.

La CLI du pipeline 3D persiste ce résultat avant son affichage final, même avec stdout indenté ou un tampon de consommateur tronqué. `agi_core/generation_3d.py` peut réconcilier un état `started`/`outcome_unknown`, ou un processus sorti en erreur après son commit de résultat, seulement si le reçu positif correspond à l’objectif et au run sauvegardé, lie réellement le GLB final et conserve ses octets. Le maillage doit contenir des surfaces finies. Une version logicielle différente au moment de la reprise ne force pas à refaire un rendu correctement produit par la version précédente ; cette version reste attachée à son résultat. Les étapes et critères de la mission continuent d’être contrôlés par l’agent.

Aucun PID mort, file ComfyUI vide, score isolé ou fichier partiel ne suffit. Un reçu négatif, absent, modifié, d’une autre entité ou d’une autre demande conserve le blocage de rejeu. Les checkpoints anciens dépourvus de l’identité du producteur ne sont pas rétroactivement validés. La mission historique de loutre conserve donc son statut d’échec et d’issue de génération à examiner : aucune nouvelle sortie neuronale de cette loutre n’a été produite par les tests de cette évolution.

Le suivi générique des sous-processus conserve également les lignes `PROGRESS:`/`SCENE_ORCH:` après épuisement du budget de logs : `process_progress.py` reconnaît les fragments, limite la ligne à 512 caractères, regroupe la dernière progression au plus une fois par seconde lors des lectures et émet la fin restante. Le résultat conservé pour le modèle reste borné par `output_chars` ; stdout n’est pas accumulé sans limite. C’est de la télémétrie déclarée par le programme, pas une preuve de qualité ou de fin de mission. Les programmes sans ce protocole gardent leurs logs bornés et leur état de processus, sans progression inventée.

Les hashes lient les octets ; ce ne sont pas des signatures ni une preuve contre un agent disposant de droits d’écriture sur tout le workspace. Le contrat distingue completion du moteur, résultat technique, conformité de la demande et ajustement physique. Il est générique, mais son intégration automatique est actuellement **3D seulement** : Image, Voix, Code et Forge nécessitent leurs adaptateurs et tests de coupure, et ne sont pas déclarés corrigés par analogie.

<a id="cli"></a>
## 10. CLI, connexion, événements et livraison

### 10.1 Entrées et configuration

La branche `main` du paquet `jobia-cli` expose `jobia`, `jbia` et l'alias historique `aurora`. Python ≥ 3.10 est déclaré ; Linux/Python 3.12 est vérifié dans cette maintenance. Les moteurs lourds ont leurs environnements et contraintes propres. Les répertoires sont résolus dans `core/locations.py` (XDG sous Linux, AppData sous Windows), avec surcharges `JOBIA_CONFIG_DIR` / `JOBIA_DATA_DIR` et migration de l'ancienne configuration Aurora sans écrasement.

Adresse : argument explicite, `JOBIA_SERVER_URL`, `AURORA_SERVER_URL`, configuration. Clé : `JOBIA_API_KEY`, `AURORA_API_KEY`, configuration. La clé doit déjà être autorisée par le bridge. La configuration est enregistrée par remplacement atomique avec un fichier temporaire unique privé. `is_configured()` respecte aussi la clé fournie dans l'environnement.

Le wrapper `aurora_cli.py` utilise le même paquet et définit seulement un défaut local en l'absence de surcharge d'adresse. Il ne préfixe plus le JSON d'un message de démarrage. Cela partage le code du client ; cela n'établit pas une parité de tous les pipelines avec React.

### 10.2 Missions et commandes locales

Deux commandes portaient auparavant le nom `run`, ce qui masquait la mission distante. Elles sont désormais distinctes :

- `jobia mission "demande" [--model ...] [--server-workspace ...] [--permissions ...]` : mission du daemon, progression SSE ou suivi JSON sur Quick Tunnel, livraison vérifiée dans le répertoire client, code de sortie non nul à l'échec, client fermé à la fin. Le niveau explicite vaut pour cette mission, sans changer le défaut sauvegardé.
- `jobia run --capability ... --fixture ... --goal ...` : boucle locale bornée d'amélioration mesurée. Elle ne devient pas une mission distante et ne démontre pas une autonomie générale.
- `jobia doctor` : diagnostic du terminal et des runtimes locaux ; `--remote` contrôle la readiness mission du bridge, et `--json` produit un résultat exploitable avec code 1 si indisponible. L'état de bout en bout SSE reste `unverified` tant qu'une vraie mission distante n'a pas été observée.
- `agents list/disable`, `mcp list` et `skills list` utilisent les méthodes réelles du bridge, ferment leurs clients et produisent une erreur si le serveur ne confirme pas l’opération. Des appels à des méthodes inexistantes empêchaient ces commandes de fonctionner. `connect`, `status` et les commandes locales image/3D/audio conservent leurs responsabilités. Un catalogue ou une installation ne prouve pas la capacité à exécuter le modèle sur la machine.

### 10.3 Transport, fichiers et permissions

`bridge.py` fournit HTTP JSON et SSE avec reprise par `Last-Event-ID`, contrôle de séquence et reprises bornées des GET. Une nouvelle mission porte une clé d'idempotence. L'interface conserve une demande dont l'acceptation est inconnue : `/retry` emploie la même clé et le même contenu. `/attach ID` suit une mission existante ; `/resume ID` reprend une mission interrompue/arrêtée/échouée/bloquée à son checkpoint. Le bridge conserve le journal sur disque, au-delà de son redémarrage. Une reprise peut utiliser un autre modèle explicitement choisi sans changer le but initial.

Les artefacts sont instantanés côté serveur dans `application/cli_artifacts.py`. Le client `transfers.py` contrôle noms, confinement, taille et SHA-256, puis termine atomiquement le fichier reçu. Les tests exécutés utilisent des données temporaires et un serveur simulé, avec réception d'un fichier réel vérifié sur disque ; le tunnel public n'est pas testé.

SAFE interdit les outils directs d'écriture, commandes et création. Les lectures/écritures directes sont confinées au workspace sauf FULL ; un sous-agent enregistré ne peut pas dépasser le niveau de son parent. **Les commandes AUTONOMOUS/STANDARD utilisent encore le shell de l'hôte, sans sandbox OS : les contrôles des chemins ne constituent pas une isolation du shell.** A03 reste partiellement ouvert. L'ancien `run_sudo_command` ne prétend plus disposer de privilèges root : une procédure administrateur distincte reste nécessaire.

### 10.4 Interface et validation

`jobia` ou `jobia ui` ouvre un espace plein écran basé sur prompt_toolkit : conversation conservée, objectif, plan, critères, preuves, fichiers reçus, journal et mesures du moteur. La colonne latérale s'efface sur les terminaux étroits. L'animation décrit une opération réellement active, sans pourcentage inventé. `jobia ui --text` conserve le parcours linéaire ; un pipe affiche une sortie statique et ne bloque pas en attendant des touches.

Raccourcis : F2 thème, F3 modèle servi observé, F4 conversation/journal/fichiers, F5 diagnostic, Tab navigation, Ctrl+C arrêt, Ctrl+Q sortie, Ctrl+N nouveau dialogue, Alt+Entrée nouvelle ligne. Commandes de l'espace : `/missions`, `/attach ID`, `/resume ID`, `/retry`, `/models`, `/theme`, `/mode`, `/permissions`, `/new`, `/quit`. Une demande locale s'exécute dans un processus séparé ; sa sortie et son reçu restent privés dans `ui-runs`, pour permettre l'arrêt et conserver les diagnostics. Une mission distante garde son identifiant dans la conversation pour un rattachement ultérieur.

Thèmes : `jobia`, `otter`, `abyss`, `plain`. Options globales : `--theme`, `--color auto|always|never`, `--animation auto|full|reduced|none`. Les couleurs et animations suivent les capacités du terminal et `NO_COLOR`. L'installation corrigée lit aussi les métadonnées Windows `Lib/site-packages` et utilise une mise à jour pip ordinaire, sans forcer le remplacement de toutes les dépendances.

```bash
# Dans aurora-remote-cli, sur Linux/macOS :
git fetch origin
git switch main
git pull --ff-only
./install.sh
jobia

# Hors interface, pour les missions :
jobia missions list --json
jobia missions watch IDENTIFIANT
jobia missions resume IDENTIFIANT --model MODELE_DISPONIBLE
jobia doctor --remote --json
```

Sous Windows, utiliser `./install.ps1` à la place de `./install.sh`, puis un nouveau terminal si le PATH vient d'être configuré. Une installation réelle locale, les tests du clavier et une matrice CI portable vérifient ce client ; ils ne valident pas les moteurs GPU sur chaque OS. La réparation NVIDIA du PC reste un préalable aux essais lourds. Le bundle React/natif n'est pas remplacé par cette interface terminal et sa parité complète reste à établir.

<a id="tunnel"></a>
## 11. Tunnel, découverte et publication d’état

Le lanceur courant démarre `cloudflared tunnel --url http://127.0.0.1:3001`, récupère l’URL temporaire, appelle `scripts/verify-tunnel-url.sh`, puis écrit les fichiers locaux de tunnel. `scripts/publish-live-link.sh` copie l’adresse dans `aurora-live/tunnel.txt`, réécrit seulement le bloc d’état du README et peut committer/pousser ces fichiers. `scripts/aurora-status-watcher.sh` surveille et peut invoquer cette publication.

### Contrôle de disponibilité du 11 octobre 2026

Le publisher vérifie désormais **le tunnel public** avec HTTP réussi et JSON `ok: true`, `service: aurora-bridge`, avant d’annoncer en ligne. Un bridge local disponible avec tunnel coupé est hors ligne. Le verrou local Linux sérialise les publications ; fetch/rebase puis push permettent de reprendre une publication précédemment refusée, même si les fichiers n’ont pas changé. Un échec remonte avec code non nul et le watcher retente à chaque cycle de 60 secondes. Arrêter seulement le watcher recalcule l’état public, au lieu d’annoncer arbitrairement la fermeture du serveur.

`aurora-live/status_check.py` est un contrôleur Python standard portable, lancé depuis GitHub Actions sans dépendre du PC. Il vérifie le tunnel toutes les cinq minutes prévues, vide `tunnel.txt` hors ligne et conserve l’adresse candidate dans `status.json` pour détecter une reprise. Le README affiche la date UTC du dernier contrôle et sa limite de fraîcheur. Le workflow recontrôle l’URL la plus récente après un conflit de push, au lieu d’écraser une rotation du lanceur. Les contrôles locaux à état identique espacés de moins de quatre minutes conservent la date précédente pour limiter les commits. Les contrôles externes utilisent `--checkpoint` pour enregistrer leur propre date et vérifier réellement leur droit de publication. Aucun secret ni état des moteurs n’est publié.

Preuves locales : huit tests du contrat portable (coupure/reprise, fermeture, URL renouvelée, mauvaises réponses/identités/JSON, URL refusée, bloc README requis, checkpoint externe distinct), deux tests Git avec remote isolé et hook refusant le premier push puis acceptant la reprise, avec et sans mise à jour concurrente, syntaxe Bash, essai HTTP réel hors ligne puis en ligne dans un répertoire temporaire (sans interrompre le studio), et contrôle réel du tunnel courant. Les modifications des scripts de publication déclenchent désormais aussi la matrice de contrats serveur. Les six jobs GitHub du contrôleur ont réussi sous Linux, Windows et macOS, Python 3.10 et 3.13 ([run 38103527284](https://github.com/juancodepyandc/aurora-live/actions/runs/38103527284)). La suite générale serveur a également réussi dans ses six jobs ([run 38103238531](https://github.com/juancodepyandc/juan-of-bike-ia-linux/actions/runs/38103238531)). Le contrôle réel et son push depuis GitHub ont aussi réussi ([run 38103527269](https://github.com/juancodepyandc/aurora-live/actions/runs/38103527269)) ; un rejet concurrent réel face au watcher local a été observé puis résolu par fetch, nouveau contrôle et push (`b8cb650` dans `aurora-live`). Cela ne valide pas un lanceur natif ni une mise en veille physique sur chacun de ces OS. La mise hors ligne après perte électrique dépend du prochain contrôle externe : ni délai instantané ni disponibilité des moteurs d’inférence garantis. Les schedules GitHub peuvent être retardés ; une panne de GitHub ou des droits de push laisse une date ancienne visible. L’ancien wrapper Bash reste destiné au lanceur Linux ; le contrôle externe couvre aussi un serveur hébergé sur les autres OS.

### Coupure réelle, reprise et découverte commune du 11 octobre

Essai local réellement effectué à 03:14 UTC : aucune mission durable ni génération Python/ComfyUI active ; arrêt des cinq services utilisateur (daemon, bridge, ComfyUI, adaptateurs, viewer), de Cloudflare et du watcher local. L’interface native et Vite sont conservés pour préserver l’état du client. Un déclenchement manuel du **même workflow externe** a publié hors ligne et vidé `tunnel.txt` en environ 13 secondes, sans publisher local. Cette mesure porte sur le workflow déclenché explicitement, pas sur le délai normal du schedule. Les cinq unités ont ensuite redémarré, le nouveau tunnel a été vérifié et publié ; le watcher a été restauré. Les adresses ancienne/nouvelle et les phases datées sont conservées dans `/home/juan/maintenance-aurora-2026-10-11/restart/lifecycle.json`. Cela simule la perte des processus serveur sous Linux, pas un redémarrage physique de Windows/macOS ni une panne électrique du stockage.

Le premier essai de raccordement CLI immédiatement après restauration a échoué ; le contrôle suivant a réussi. La cause précise de ce premier échec transitoire n’est pas démontrée. L’accès public et la readiness complète des moteurs restent distincts. Les diagnostics installés après stabilisation sont `ok`, `ready` et `gpu_ready` vrais.

Le CLI récupère désormais l’adresse enregistrée périmée depuis les cinq lectures communes `doctor`, `status`, `version`, `tools` et `models`, après vérification du diagnostic authentifié du nouveau serveur. Cette amélioration bénéficie aux catalogues et diagnostics de tous les modules ; elle ne rejoue aucun POST, téléchargement ou flux. Les identifiants des missions acceptées par une instance `Bridge` retiennent leur hôte d’acceptation : leurs GET, POST, DELETE et flux restent sur cet hôte même si une consultation de métadonnées a récupéré une nouvelle adresse. Une mission interrompue nécessite toujours une reprise explicite suivant le contrat durable.

Découverte : priorité maintenue à l’URL explicite, aux variables d’environnement canonique/ancienne et à la configuration enregistrée. Les sources automatiques sont l’API Contents de GitHub et, si son transport échoue ou si elle renvoie 403/429/5xx admissibles, le fichier raw du **même éditeur**. Une réponse API vide (hors ligne), invalide ou non conforme ne bascule pas sur un cache raw éventuellement ancien. Les URL publiées sont exclusivement HTTPS avec un seul label `trycloudflare.com`, sans identité intégrée, port alternatif, chemin ou paramètres. Les réponses et données base64 sont contrôlées et limitées en taille. Ces lecteurs demeurent dépendants de GitHub ; ni scan réseau implicite, ni mDNS, ni serveur alternatif arbitraire ne sont ajoutés.

Validation : 48 tests ciblés transport/découverte/reprise ; archive propre du CLI publié, 838 tests réussis, 18 ignorés et cinq subtests en local ; six jobs Linux/Windows/macOS avec Python 3.10/3.13 réussis ([run 38107980033](https://github.com/juancodepyandc/aurora-remote-cli/actions/runs/38107980033)). Sur le CLI **installé**, chaque appel direct status/version/tools/models depuis l’ancienne URL a retrouvé la nouvelle et répondu correctement ; les lecteurs GitHub API et raw ont retourné la même adresse. Le viewer d’un assemblage déjà livré a été rouvert via le nouveau tunnel en Chromium mobile 390×844 : quatre éléments présents, assemblé/éclaté et couleurs fonctionnels, application principale sans débordement horizontal ni erreur JavaScript relevée. Le ZIP d’assemblage téléchargé via le nouveau tunnel a la même empreinte SHA-256 que la livraison antérieure (`3f6f203eba34eadb32eccd88e3025545ccaefe3e21ce2673d5fcbc853f7524c8`). Le lanceur normal `start-aurora.sh` a terminé avec code 0, reconstruit les bundles périmés et réutilisé les endpoints protocolaires, le tunnel et le watcher ; un seul processus de tunnel, de watcher et d’interface native demeure. Les fichiers de génération demeurent disponibles ; cette validation n’est pas une nouvelle génération neuronale ni une certification de tous les moteurs. Preuves JSON, captures et journaux dans le même répertoire privé `restart/`.

**Attention opérationnelle :** ces scripts ne sont pas de simples vérificateurs en lecture seule. Ne pas les lancer pendant un audit documentaire en pensant qu’ils n’ont aucun effet externe. Aucun lancement/publication de cette nature n’est nécessaire pour lire ce maître.

Le dépôt `aurora-live` est un panneau de découverte. Il ne doit pas contenir clés, poids, sessions ou données d’entraînement. Un lien temporaire peut devenir périmé, et la disponibilité de GitHub est une dépendance supplémentaire du parcours de découverte.

### Amélioration proposée du parcours distant

1. Choisir un endpoint stable et un transport adapté au streaming. Un tunnel nommé est une piste ; sa configuration, son domaine, les droits et les tests restent à réaliser.
2. Tester le trajet externe avec une petite tâche non destructive : auth refusée/acceptée, flux en temps réel, coupure, reprise, arrêt et téléchargement vérifié.
3. Séparer état public et readiness privée. Une page d’accueil en HTTP 200 ne prouve pas l’état d’Ollama, de la file GPU, du daemon ou des outils.
4. Conserver un identifiant de serveur/build ; détecter qu’un client parle au bon backend après rotation de tunnel.
5. Harmoniser URL des API, assets, websocket éventuel et SSE. Un chemin `file://`, un localhost distant ou un blob navigateur ne constitue pas une livraison réseau.

<a id="agents"></a>
## 12. Agents, commandes, profils UI et skills

Le registre d’exécution unifié (`aurora.hierarchy.v2`) est défini dans `application/agent_registry.py` et synchronisé avec `application/src/services/auroraAgents.ts` (`MODULE_FEATURE_SUBAGENTS`) ainsi qu’avec `../aurora-remote-cli/aurora_cli/local_mission.py` (`BUILTIN_MODULE_AGENTS`). Il structure l’architecture en **95 rôles spécialisés** (**1 Orchestrateur Suprême**, **19 Agents Maîtres de Module** et **75 Sous-Agents Fonctionnels**) afin qu’un agent unique soit responsable de chaque fonctionnalité sans jamais mélanger les périmètres (`files_owned`, `routes_owned`, `never_touch`). Ses 95 définitions décrivent des contrats de responsabilité et de routage, pas 95 processus système permanents.

Il existe plusieurs systèmes complémentaires :

| Système | Source / chargement | État documentaire |
|---|---|---|
| Registre Runtime & API Hiérarchique | `application/agent_registry.py`, `/api/agents/list`, `/api/agents/hierarchy`, `/api/agents/resolve`, `/api/agents/<name>` | 95 agents (1 orchestrateur + 19 maîtres + 75 sous-agents fonctionnels) avec frontières `files_owned` / `routes_owned` / `never_touch` |
| Profils & Sous-Agents UI | `application/src/services/auroraAgents.ts` (`AURORA_AGENTS_DEFAULT`, `MODULE_FEATURE_SUBAGENTS`), Team Manager et stores | Personas maîtres par module + injection automatique des sous-agents fonctionnels dans les prompts système |
| Registre Local Mission CLI | `../aurora-remote-cli/aurora_cli/local_mission.py` (`BUILTIN_MODULE_AGENTS`) | Parité complète des 95 agents maîtres et sous-agents côté CLI `jobia` |
| Agents de développement | `.claude/agents/*.md`, frontmatter YAML, hooks et tracker | Projections générées par `doc_master.py --write` depuis l’annexe exportable |
| Commandes de développement | `.claude/commands/*.md` | Instructions chargées par l’outil hôte ; fichiers nécessaires à la découverte |
| Agents dynamiques CLI | JSON sous répertoire de données Aurora | Création persistante par outil de mission ; réutilisation par `spawn_agent` avec permissions bornées par le parent |
| Skills Aurora | `.aurora/skills/<nom>/SKILL.md` dans workspace, parent, utilisateur, puis `/etc/aurora/skills` | Missions daemon : découverte puis `read_skill` explicite et borné, sans injection automatique de corps étrangers à la demande ; les autres consommateurs de contexte conservent leurs contrats ; création sans écrasement |
| MCP | Configurations, découverte et exécution d’outils | Un outil découvert doit être autorisé et appelé pour compter comme utilisé |

### 12.1 Matrice d’attribution : 1 Agent Maître par Module + Sous-Agents par Fonctionnalité

| Module | Agent Maître (`role_type: master`) | Sous-Agents Fonctionnels (`role_type: subagent`) | Périmètre exclusif (`files_owned` / `routes_owned`) |
|---|---|---|---|
| **0. Orchestration** | `aurora-orchestrator` | Délègue aux 19 Agents Maîtres | `application/agent_registry.py`, `application/src/App.tsx`, `/api/agents/*` |
| **1. Conversation / Chat** | `conversation-lead` (alias `chat-lead`, persona *Lyra*) | `conversation-intent-router`, `conversation-pipeline-tuner`, `conversation-web-factchecker`, `conversation-memory-keeper`, `conversation-vision-multimodal` | `ChatModule.tsx`, `chatPipeline.ts`, `llm.ts`, `memoryService.ts`, `/api/chat*`, `/api/web/*`, `/api/vision/*` |
| **2. Code & Logiciel** | `code-lead` (persona *Glyph*) | `code-architecture-planner`, `code-design-architect`, `code-backend-performance`, `code-fidelity-auditor`, `code-sandbox-runner`, `code-delivery-packager` | `CodeModule.tsx`, `fidelityScorer.ts`, `brandRegistry.ts`, `/api/code/*`, `/api/projects/*` |
| **3. Image & Photo** | `image-lead` (persona *Iris*) | `image-prompt-director`, `image-flux-stylist`, `image-reference-researcher`, `image-upscale-16k-pbr`, `image-job-cancellation`, `image-output-organizer` | `ImageModule.tsx`, `comfy_bridge.py`, `imageWorkflows.ts`, `/api/image/*`, `output/image/creations/`, `output/image/modifications/` |
| **4. Dessin & Character Forge** | `drawing-lead` (persona *Sumi*) | `drawing-canvas-stroke`, `drawing-sketch-interpreter`, `drawing-controlnet-renderer`, `drawing-character-forge` | `DrawingModule.tsx`, `CharacterForgeModule.tsx`, `/api/drawing/*`, `/api/character/*` |
| **5. 3D, CAO & Assemblage** | `3d-lead` (persona *Atlas*) | `3d-pipeline-router`, `3d-neural-generator`, `3d-mesh-postprocessor`, `3d-texture-lead`, `3d-quality-rescuer`, `3d-motion-rigger`, `3d-motion-lead`, `3d-cad-engineering`, `3d-assembly-kinematics`, `3d-splat-telemetry`, `3d-viewer-lead` | `ThreeDModule.tsx`, `pipeline_3d.py`, `hunyuan3d_server.py`, `postprocess_3d.py`, `bake_colors_onto_glb.py`, `validate_3d_output.py`, `rig_glb.py`, `cad_engine.py`, `scene_3d.py`, `SplatViewer.tsx`, `Telemetry3DPanel.tsx`, `/api/3d/*` |
| **6. Vidéo & Cinéma** | `video-lead` (persona *Cinéma*) | `video-storyboard-director`, `video-motion-director`, `video-hymotion-kinematics`, `video-talking-head` | `VideoModule.tsx`, `cinema_bp_routes.py`, `/api/video/*`, `/api/cinema/*` |
| **7. Voix & Audio** | `voice-lead` (persona *Écho*, distinct de Lyra depuis le 12/11) | `voice-stt-transcriber`, `voice-tts-stt-tuner`, `voice-lipsync`, `voice-live-duplex` | `VoiceModule.tsx`, `voiceService.ts`, `/api/voice/*`, `/api/stt`, `/api/tts` |
| **8. Academy & Sciences** | `learning-lead` (persona *Sage*) | `learning-formal-oracle`, `learning-bac-curator`, `learning-quiz-verifier`, `learning-lab-integrator` | `AcademyModule.tsx`, `LearningModule.tsx`, `scientific_oracle.py`, `/api/learning/*` |
| **9. Simulateur Scientifique** | `simulator-lead` | `simulator-physics-engine`, `simulator-fluid-particles`, `simulator-chemistry-electronics`, `simulator-scene-io` | `SimulatorModule.tsx`, `/api/simulator/*` |
| **10. Cybersécurité** | `cyber-lead` (persona *Phantom*) | `cyber-symbolic-zeroday`, `cyber-closedloop-patcher`, `cyber-lab-builder`, `cyber-pyops-keeper`, `cyber-network-recon` | `CyberModule.tsx`, `/api/cyber/*` |
| **11. Cowork & Extension** | `cowork-lead` (persona *Navi*) | `cowork-orchestrator-tuner`, `cowork-connector-keeper`, `cowork-safety-auditor`, `cowork-doc-extractor` | `CoworkModule.tsx`, `coworkPlanner.ts`, `machineConnectors.ts`, `extension/`, `/api/cowork/*` |
| **12. Business Intelligence** | `business-ceo` (persona *Sovereign*) | `business-market-research`, `business-financial-analyst`, `business-risk-manager`, `business-entrepreneur`, `business-quant`, `business-economist`, `business-technical`, `business-critic`, `business-auditor` | `BusinessModule.tsx`, `business_intelligence.py`, `/api/business/*` |
| **13. Entraînement & Modèles Renforcés** | `training-lead` | `training-control-supervisor`, `training-kaggle-cloud`, `training-3d-flow-dpo`, `training-multi-module-dpo`, `training-audit-evaluator`, `training-reinforced-registry` | `auto_rl/*`, `train_3d_nocturne_lora.py`, `modele/renforce/*`, `/api/models/reinforced*`, `/api/training/*` |
| **14. Missions & Épistémique** | `missions-lead` | `missions-store-lease`, `missions-protocol-verifier`, `missions-epistemic-recovery`, `missions-delegation-spawner` | `auroraMissionStore.ts`, `mission_protocol.py`, `epistemic_engine.py`, `/api/missions*` |
| **15. Bridge, GPU & Tauri** | `bridge-doctor` | `bridge-routes-contract`, `bridge-gpu-governor`, `bridge-tauri-native`, `bridge-systemd-watchdog` | `bridge_server.py`, `gpu_governor.py`, `vite_bp_routes.py`, `src-tauri/`, `/api/health`, `/api/gpu/*` |
| **16. CLI, Tunnel & Web 3034** | `cli-tunnel-lead` | `cli-jobia-tui`, `tunnel-validator`, `cli-artifact-delivery`, `web-action-runner` | `aurora-remote-cli/aurora_cli/*`, `aurora_workspace_server.py`, `scripts/tunnel/*`, `/api/cli/*` |
| **17. Mémoire Vectorielle** | `memory-lead` | `memory-vector-indexer`, `memory-episodic-consolidator` | `memoryService.ts`, `/api/memory/*` |
| **18. Protocole MCP** | `mcp-lead` | `mcp-stdio-prober`, `mcp-tool-executor` | `/api/mcp/*`, `/api/cli/mcp/*` |
| **19. Skills Réutilisables** | `skills-lead` | `skills-curator-creator`, `skills-context-injector` | `.aurora/skills/*`, `/api/skills/*`, `/api/cli/skills/*` |

La hiérarchie historique des fichiers `.claude/agents/*.md`, les commandes et les règles locales restent incorporées dans l’annexe exportable. Les exigences de modèle inscrites dans leurs frontmatters sont des réglages existants de ces agents, pas une recommandation de modèle pour l’application utilisateur.

Les hooks configurés dans `.claude/settings.json` couvrent routage de prompt, dispatch, fin de tâche, dernier commit, démarrage de session et précompaction. Leur simple déclaration ne prouve pas que la version de l’outil les invoque effectivement ; certains matchers emploient des noms historiques. Le linter doit être réparé avec son tracker, sans inventer l’historique des missions.

### Source unique sans casser les chargeurs

Les chargeurs actuels lisent des noms de fichiers précis. Supprimer physiquement toutes les définitions `.md` les désactiverait. Le compromis fonctionnel retenu est **une source éditable dans ce maître**, plus des fichiers de compatibilité matérialisés aux chemins attendus. Ils se régénèrent avec `doc_master.py --write` et se contrôlent sans option.

Les instructions sont des blocs de données Markdown délimités ; elles ne deviennent pas toutes des consignes globales pour l’IA qui lit l’architecture. Seul le rôle choisi doit guider son travail, avec les instructions de l’utilisateur et de l’outil hôte.

Aucun `SKILL.md` propre aux trois dépôts n’a été trouvé dans l’inventaire initial. Les skills externes et ceux installés dans les outils globaux ne sont pas supprimés. Pour ajouter un skill Aurora au maître, déclarer son chemin d’export, conserver ses ressources nécessaires et tester sa découverte réelle. Une future création par l’API peut encore écrire un `SKILL.md` ; il faudra ensuite l’intégrer à la source documentaire si c’est une instruction pérenne.


<a id="entrainement"></a>
## 13. Entraînement, évaluation et intégration d’adaptateurs

`auto_rl/` vise une optimisation locale auditable de modèles de base conservés. Le cycle général est : profil/curriculum → essais → préférences/récompenses → travail distant borné si nécessaire → récupération → audit local → promotion explicite d’un adaptateur compatible.

| Groupe | Fichiers | Responsabilité |
|---|---|---|
| Pilotage | `campaign.py`, `cli.py`, `control.py`, `config.py`, `cycle_app.py` | Campagnes, état durable, arrêt, profils et UI de contrôle |
| Jeux de tâches | `curriculum.py`, `challenge_curriculum.py`, `learning_curriculum.py`, `temporal_tasks.py` | Familles d’entraînement et d’audit séparées, cas reproductibles |
| Optimisation | `preference_cycle.py`, `preference_train.py`, `lora.py`, `adapters.py`, `strategy.py` | Préférences, corrections de poids, stratégie et budgets |
| Calcul distant | `cloud.py`, `cloud_worker.py`, `autonomous_train.py`, `kaggle_bridge.py` | Exécution Kaggle et collecte, sans confondre sortie distante et promotion locale |
| Moteurs et mesures | `backends.py`, `comfy_backend.py`, `temporal_backend.py`, `evaluation.py`, `judges.py`, `temporal_judges.py` | Inférence réelle ou contrats explicitement simulés, évaluations par domaine |
| Traçabilité | `storage.py`, `versions.py`, `lineage.py`, `failure_memory.py`, `rollout_cache.py` | Provenance, parent, audit, échecs et réutilisation sous contrat identique |
| Production | `runtime.py`, `serve.py`, `integration.py`, `image_runtime.py`, `hymotion_infer.py`, `media.py` | Sélection et chargement d’un adaptateur audité correspondant au modèle de base |
| Boucle professeur (section 1.36) | `professor/run.py`, `suites.py`, `sources.py`, `generators*.py`, `graders.py`, `weakness.py`, `train.py`, `compare.py`, `kaggle_runner.py`, `export.py`, `install.py`, `report.py` | Diagnostic des points faibles d’un modèle Ollama réellement appelé, entraînement LoRA ciblé sur une autre machine, examen apparié sur questions inédites, verdict pré-enregistré, installation réversible |

Depuis le 12 novembre, le seul chemin qui entraîne puis vérifie un modèle texte appelé par l’application est `auto_rl/professor/` (section 1.36) : l’examinateur et l’entraîneur sont deux machines, les corrigés sont déterministes et un adaptateur n’est installable qu’après un verdict `promote` dont l’examen couvre tous les modules servis par le tag, puis le même examen rejoué tel que servi par Ollama. Les anciens scripts cloud (`kaggle_sync/kernel/train.py`, substitut de `colab_live_bridge.py`) n’entraînaient aucun modèle de l’application ; leurs scores ne sont plus affichés comme des mesures.

Les tâches Code/Cyber/Cowork peuvent partager des oracles synthétiques, sans que cela certifie la maîtrise générale d’un environnement. Les mesures Conversation, Voix, Image, 3D, Vidéo, Animation et Apprentissage ont des critères distincts. Les métriques temporelles et visuelles sont parfois des proxys : ne pas les présenter comme preuve complète de sens ou d’intention.

Le service 11435 expose une surface d’inférence compatible avec certains usages Ollama pour les modèles audités. Son `/health` avait `validated_models=0` lors du contrôle précédent : « service prêt » et « adaptateur validé disponible » sont deux états différents.

La reprise d’un cycle peut réutiliser des préférences et lots conservés ; elle n’est pas nécessairement une restauration exacte de l’état de l’optimiseur. Une campagne qui arrête un module et passe au suivant doit conserver le motif et le verdict, sans transformer l’absence de résultat en promotion.

<a id="ressources"></a>
## 14. Stockage, RAM, VRAM et performance

### 14.1 Ne pas confondre les mesures

Les poids sur disque, la mémoire vive du processus, le cache du système, la VRAM, le contexte d’inférence et le swap sont des mesures différentes. Un fichier de 52 Go ne prouve pas une utilisation de 52 Go de RAM. Une estimation doit considérer le chargement effectif, la quantification, l’offload, les activations, les buffers et le cache du contexte ; le verdict pratique doit être mesuré.

Ollama documente que concurrence et longueur du contexte affectent la mémoire, et fournit des réglages de nombre de modèles chargés, parallélisme et durée de résidence. Appliquer ces réglages au processus réellement en service, pas seulement à un shell de lancement. [Ollama — FAQ](https://docs.ollama.com/faq) (consulté le 24/09/2026).

### 14.2 Profils et choix de modèles présents

| Rôle | Source effective à consulter | Valeur constatée dans le code |
|---|---|---|
| Conversation frontend | `src/config/models.ts` | `orcarouter/Qwen3.8-27B-Uncensored` avec logique adaptative |
| Code frontend local | Même fichier + sélection de pipeline | `qwen3-coder:30b` comme primaire local |
| CLI par défaut | `bridge_server.py::_ext_default_model()` | Préférence à `qwen3-coder-next:q4_K_M` parmi les modèles présents |
| Gateway AGI | `agi_core/llm_gateway.py` | Défaut `qwen3-coder-next:q4_K_M`, override possible par appel |
| Vision live | `src/config/models.ts` | `qwen3-vl:8b` ; un profil haute qualité différent existe |
| Image | `src/config/models.ts`, workflow ComfyUI exécuté | FLUX.2 GGUF, encodeur Mistral, VAE ; présence réelle à contrôler |
| STT/TTS | Config et `voice_service.py` | faster-whisper large-v3-turbo / Kokoro, parcours de secours |

Les modèles supplémentaires catalogués par Ollama sont des installations disponibles, pas une liste de modèles actuellement résidents. `/api/tags` et `/api/ps` ne mesurent pas la même chose. Les constantes de modèle doivent être rapprochées des poids résolus et des paramètres d’une vraie requête.

### 14.3 Poste examiné

Ubuntu 24.04, environ 32 Go physiques de RAM (30 Gio affichés), RTX 5070 Ti avec environ 16 Gio de VRAM, swap actif de 64 Gio. Le nettoyage précédent a rendu environ 64 Gio disponibles sur le SSD ; cette valeur est datée et varie. Les modèles, environnements, bases et code ont été conservés.

ComfyUI était lancé par systemd avec `--novram --disable-cuda-malloc --disable-async-offload --reserve-vram 1.5`. Le lanceur applicatif utilise aussi `comfy_runtime.py` pour décider de paramètres. Aucune assertion de performance ne doit ignorer cette différence entre configuration disponible et ligne de commande active.

### 14.4 Mesure à effectuer avant optimisation

Pour chaque cas : fixer modèle, hash/version des poids, prompt, seed quand applicable, contexte, résolution et workflow. Mesurer séparément attente, chargement, premier token/aperçu, inférence, post-traitement et transfert. Collecter pics RAM/VRAM, swap réellement utilisé, erreurs, annulations et qualité. Comparer froid/chaud et plusieurs répétitions ; publier médiane et p95 si l’échantillon le permet.

Réduire steps, contexte ou précision sans mesure peut réduire la qualité. Garder un gros modèle résident peut accélérer le dialogue mais pénaliser FLUX/3D. Une politique commune de réservation et de priorité utilisateur est préférable à des évictions croisées dispersées.

<a id="exploitation"></a>
## 15. Exploitation et diagnostic

### 15.1 Vérifications en lecture seule

```bash
systemctl --user status aurora-bridge aurora-comfyui aurora-trained-models --no-pager
systemctl status ollama --no-pager
ss -lnt
free -h
swapon --show
df -h /
nvidia-smi
curl --fail --silent http://127.0.0.1:11434/api/tags
curl --fail --silent http://127.0.0.1:11434/api/ps
curl --fail --silent http://127.0.0.1:8188/system_stats
curl --fail --silent http://127.0.0.1:11435/health
python3 aurora_cli.py doctor
```

Ne pas afficher une configuration de secrets pour diagnostiquer une simple connexion. Les résultats des commandes doivent être interprétés : inventaire de modèles ≠ résidence, service actif ≠ mission possible, HTTP 200 ≠ réponse sémantiquement correcte.

### 15.2 Démarrage et construction

- `start-aurora.sh` coordonne première initialisation Linux, Ollama, ComfyUI, bridge, daemon, UI et éventuellement tunnel/publication. Il peut installer, construire, démarrer et publier : ce n’est pas un simple test.
- `scripts/linux/` contient bootstrap, première exécution, installation 3D et vérification de pile. Les dépendances CUDA, Conda, Blender et extensions natives doivent correspondre au matériel et aux versions résolues.
- Développement web : depuis `application`, `npm run dev:web`. Vérification frontend : `npm run check`. Binaire natif : commande Tauri du manifeste et toolchain Rust prévue.
- `bridge_doctor.py --check-only` est destiné au diagnostic ; les autres modes peuvent relancer ou mettre à jour. Examiner les effets du mode demandé avant de le lancer.
- `restart_tunnel.py`, `scripts/verify-tunnel-url.sh`, le lanceur et le watcher ne sont pas interchangeables. Suivre le trajet réellement utilisé.

### 15.3 Diagnostic par symptôme

| Symptôme | Vérifier d’abord | Ne pas conclure trop tôt |
|---|---|---|
| Interface ancienne | Identifiant du bundle, Vite vs dist vs Tauri | « Le correctif source est faux » avant vérifier le build servi |
| CLI connecté mais mission bloquée | Bus 3002, daemon, publication IPC, événements et modèle réel | « Ollama fonctionne donc toute la mission fonctionne » |
| Distant inaccessible | Adresse publiée, DNS, tunnel vivant, endpoint de destination, auth | « Le fichier tunnel existe donc il est valide » |
| Tokens reçus seulement à la fin | Transport SSE réel, type de tunnel, buffering | « Il suffit d’augmenter le timeout du modèle » |
| Génération lente | Temps de chargement, file GPU, résidence, contexte, offload, swap | « La taille du fichier modèle est la RAM utilisée » |
| Fichier absent sur le client | Manifeste, chemin autorisé, téléchargement, checksum, destination | « Créé sur le serveur signifie livré » |
| Résultat médiocre mais valide | Corpus sémantique et critères de demande | « JSON/GLB/PNG valide signifie travail réussi » |

<a id="contrats"></a>
## 16. Contrats à harmoniser entre les trois parcours

Ce sont des **cibles de conception**, à introduire progressivement sans annoncer qu’elles existent déjà partout.

| Contrat | Champs / propriétés nécessaires | Validation |
|---|---|---|
| Requête de job | ID/idempotence, type, paramètres, modèle résolu, profil, workspace, permissions | Même requête reçue deux fois : une seule opération |
| État | accepted, queued, running, cancel_requested, cancelled, failed, completed | Transition terminale unique, persistance et version |
| Événement | job_id, séquence, type, date, payload, version | Ordre, déduplication, reprise, borne de rétention |
| Erreur | code stable, étape, message, retryable, diagnostics expurgés | Erreur exploitable et code de sortie cohérent CLI |
| Artefact | identifiant, type, nom sûr, octets, SHA-256, provenance, URL autorisée | Écriture temporaire puis validation atomique ; aucun fichier tronqué annoncé complet |
| Validation | technique, conformité, qualité, preuves, non-vérifié | Statuts séparés ; simulation explicitement marquée |
| Capacités | moteur/version, outil réel, readiness, mémoire, permissions | UI et CLI présentent des possibilités constatées |
| Configuration | valeur demandée, valeur résolue, origine et override | Même profil observable depuis chaque surface |

« STANDARD » dans la table de permissions est une capacité d’exécution, pas le nom d’un protocole et pas la preuve qu’un outil est isolé. De même, OpenAPI, SSE, MCP et les manifests de fichiers sont des contrats différents ; adopter un nom de standard ne remplace pas la vérification de sa mise en œuvre.

<a id="validation"></a>
## 17. Validation, tests et qualité

### 17.1 Pyramide utile

1. Contrôles de schéma et unités : parsing, flux interrompu, curseur, autorisation, chemins, erreurs, budgets.
2. Intégration locale avec moteurs substitués : orchestration, annulation, livraison, replay et états terminaux.
3. Petite génération réelle locale : modèle réellement utilisé, fichier produit et qualité évaluée.
4. Même cas depuis application standard, navigateur distant et CLI ; corpus, paramètres et critères communs.
5. Pannes injectées : processus arrêté, réseau coupé, disque presque plein dans un environnement de test, mémoire limitée, fichier incomplet. Ne pas déstabiliser le PC utilisateur pour un test.

Les tests existent dans `application/src/__tests__/`, `application/test_cli_mission_events.py`, `tests_agi/`, `tests_auto_rl/`, `../aurora-remote-cli/tests/`, `.claude/hooks/` et plusieurs scripts d’audit. L’index donne leurs fichiers. Un ancien rapport « tests passés » ne remplace pas une exécution après modification.

### 17.2 Qualité par domaine

| Domaine | Critères d’acceptation concrets |
|---|---|
| Conversation | Réponse à la question, contexte respecté, sources réelles, faits distingués des hypothèses |
| Code | Installation reproductible, tests pertinents, comportement demandé, absence de faux succès et de perte de fichiers |
| Image | Sujet, nombre, relations spatiales, couleurs, identité, texte, édition et référence |
| Dessin | Graphe valide, relations orientées correctes, exactitude factuelle, lisibilité |
| 3D | Fichier, échelle, axes, géométrie, silhouette, UV/matériaux, rig et animation |
| Voix | Transcription, prononciation, intelligibilité, latence et continuité |
| Academy | Exactitude vérifiable, adaptation au niveau, absence de correction inventée |
| CLI/tunnel | Même tâche exécutée, progression reçue, reprise sans doublon, artefacts vérifiés |

### 17.2.1 Contrôles de l’évolution architecture / insertion du 13 octobre

Observation locale : 536 tests et 206 sous-tests réussis dans la suite complète `tests_agi tests_auto_rl`, avec quatre avertissements trimesh portant sur des volumes intermédiaires. Après les derniers contrôles de cycle de vie, 26 tests ciblés reçus/génération/catalogue/insertion/API réussis. La compilation TypeScript/Vite réussit. Les viewers original et assemblage/insertion passent en Chromium avec les formats émulés Pixel 7, iPhone 13, iPad Mini et Desktop Chrome (ce n’est pas un essai physique Safari/iOS) ; le second appelle effectivement Flask, charge les STL/GLB empaquetés, compare au moins six directions et conserve la limite d’ajustement physique dans son message.

Mise en service locale au commit `5623f49` : bridge et daemon redémarrés après contrôle d’absence de missions actives, de jobs Python et de demandes ComfyUI ; santé locale et tunnel HTTP 200. Essai public authentifié `eng_7592e4b7b5a64a83abce376b44a918e6` : export réel de la géométrie de test de 340 mm, profil Ender-3 V3 SE, deux pièces, trois plaques et enveloppe de composant imposée ; vues assemblée/éclatée et plaques manipulées dans les quatre formats Chromium. Cela vérifie le transport et la fabrication géométrique de ce cas, pas une génération neuronale fidèle ni une impression physique. La CI navigateur a ensuite révélé un import de cancellation manquant dans le banc Forge, ajouté lors de la fusion distante : le banc couvre désormais aussi l’arrêt des deux opérations serveur connues, avec conservation de leurs identités. Les matrices GitHub du nouveau commit restent à consulter avant toute conclusion de portabilité complète.

Contrôle du CLI installé après déploiement : `aurora status` retrouve le tunnel courant ; `export3d` produit trois archives vérifiées (géométrie, original texturé, assemblage). Le GLB de la variante texturée est identique aux octets du GLB fourni. Un STL dépourvu de textures est correctement refusé pour cette variante. L’assemblage mesuré de 340 mm fournit deux pièces et deux pions ; le viewer local lancé par le CLI est manipulé puis rechargé en Chromium Pixel 7 et bureau. Le précontrôle des imports moteurs annonce TRELLIS et Hunyuan disponibles, sans charger leurs poids ni effectuer une nouvelle inférence. **Checkpoint final 3D non atteint** : ces mesures ne remplacent pas une nouvelle génération complète évaluée sur la fidélité de tous les éléments du prompt, une vérification des détails de segmentation couleur et une calibration/impression physique. Les trajectoires avec rotation et l’ordre complet de montage restent hors de la preuve d’insertion rectiligne.



Les contrôles géométriques utilisent des fichiers générés déterministes : paroi inter-échantillons, solide concave, trou réel d’un tore, placement rigide et changement de contenu. Ce sont des tests du calcul et de l’intégration, pas une nouvelle génération neuronale, ni des mesures de la beauté de la loutre historique. L’environnement Python vierge du viewer original confirme ses dépendances déclarées. La matrice CI couvre Linux, Windows et macOS ; son résultat de cette évolution doit être consulté avant de la dire entièrement verte. Les anciennes exécutions ont révélé un moteur absent forcé en test et un démarrage de fixture macOS expiré ; la sélection du moteur et le diagnostic/parser de démarrage ont été corrigés. Les journaux détaillés restent dans le dossier privé de maintenance.

Le cycle de vie d’ingénierie refuse désormais de retirer la référence d’un projet actif. Un arrêt en file est atomique ; si un worker gagne la course d’admission, la demande devient un vrai signal d’arrêt, pas un événement de succès inventé. Le retrait d’un projet terminé masque son entrée sans détruire ses fichiers ni ses preuves. Le retrait et la reprise par d’autres clients restent des opérations distinctes : ce contrôle ne constitue pas une transaction atomique globale fichiers/base/clients.

### 17.2.2 Moteur épistémique adaptatif à 3 régimes et module Aurora Business Intelligence (16 octobre 2026)

1. **Moteur épistémique adaptatif à 3 régimes (`KNOWN_CANONICAL`, `KNOWN_OPTIMIZABLE`, `UNKNOWN_EXPLORATORY`)** :
   - Implémenté dans `application/python-services/scientific_oracle.py`, `application/mission_api.py` (`POST /api/cli/epistemic/evaluate`), `aurora_cli/epistemic.py` et `aurora_cli/bridge.py` (`Bridge.epistemic_evaluate`).
   - **Régime 1 (`KNOWN_CANONICAL`)** : réutilise les skills vérifiés (`.aurora/skills`) et algorithmes canoniques sans réinventer l'existant.
   - **Régime 2 (`KNOWN_OPTIMIZABLE`)** : ancre sur la solution de référence $f_{\text{base}}$, formule une hypothèse d'optimisation Pareto $f_{\text{opt}}$ et vérifie formellement/empiriquement l'équivalence stricte des sorties ainsi que le gain mesuré.
   - **Régime 3 (`UNKNOWN_EXPLORATORY`)** : génère des hypothèses réfutables concurrentes ($H_1 \dots H_k$), les départage via un anneau polynomial multivarié exact $\mathbb{Q}[x_1\dots x_n]$ et un solveur 32 bits pur Python (accéléré par SymPy/Z3 si installés), puis capitalise la découverte en skill via `create_skill`.
   - **Portabilité CI multi-plateforme** : remplacement de `select.select` POSIX par `queue.Queue` + thread lecteur dans `agi_core/context.py`, normalisation POSIX de `server_path` dans `application/cli_inputs.py`, encodage UTF-8 explicite dans les tests d'ingénierie et `actions/setup-node@v6` (Node 24) dans `.github/workflows/mission-contracts.yml`.

2. **Module Aurora Business Intelligence (`business` — Section A Business Lab & Section B Business Live)** :
   - **Architecture** : `application/business_intelligence.py`, `application/python-services/business_engine.py`, `application/src/views/BusinessView.tsx`, routes `/api/business/overview`, `/api/business/market/quotes`, `/api/business/lab/portfolio`, `/api/business/lab/live-tick`, `/api/business/lab/action`, `/api/business/chat`, `/api/business/lab/simulate`, `/api/business/lab/train`, `/api/business/council/deliberate`, `/api/business/live/viability`, `/api/business/live/governance` et `/api/business/compute/quotas`.
   - **Section A — Aurora Business Lab & Simulation Temps Réel (« En Direct »)** : capital fictif paramétrable (`100 €`, `1 000 €`, `10 000 €`, `100 000 €`, `1 000 000 €` ou personnalisé, `0 €` réel engagé), connecteurs de marché publics horodatés en direct (BCE Frankfurter `EUR_USD_FX`, Binance Spot `BTCEUR`, CoinGecko, Yahoo Finance v8 `CW8.PA`, `^GSPC`, `^FCHI`, `GC=F`) avec qualification de provenance (`REALTIME_PUBLIC_FEED`, `DELAYED_QUOTE`, `HISTORICAL_VERIFIED`, `SYNTHETIC_STRESS_SCENARIO`), réévaluation temps réel du portefeuille et des entreprises numériques virtuelles (`POST /api/business/lab/live-tick` et `POST /api/business/lab/action`), et client HTTP multi-origine résilient (`businessApiFetch`) éliminant tout échec de chargement (`Load failed`) entre WebView Tauri et bridge Flask.
   - **Copilote Conversationnel Business (`POST /api/business/chat`) & Séparation stricte Mode Débutant / Mode Expert** : interface conversationnelle en langage naturel français permettant de piloter le capital fictif, d'exécuter des achats ou créations d'activités virtuelles en direct et d'interroger le Conseil des 10 Agents. En **Mode Débutant** (`pedagogicalMode=true`), le curseur de fiscalité paramétrable et tout le jargon quantitatif/fiscal (`Sortino`, `IC 95%`, `Drawdown P90`, `Walk-Forward`, `LTV/CAC`, `DSO`, `BFR`) sont intégralement masqués et remplacés par des montants nets en poche (toutes charges et taxes déduites automatiquement en coulisses).
   - **Validation Walk-Forward & Récompense Anti-Martingale** : découpage chronologique strict `60% Train / 20% Validation / 20% Unseen Test`, simulations Monte-Carlo multi-régimes (récession 2008, choc inflationniste 2022, choc CAC), optimisation bayésienne du ratio de réserve et détecteur anti-Martingale pénalisant toute escalade d'exposition après perte. Un backtest ou une simulation n'est jamais présenté comme une garantie de gain réel.
   - **Section B — Aurora Business Live & Risk Manager Indépendant** : moteur déterministe non-LLM (`IndependentRiskManager`) doté d'un droit de veto absolu (plancher de réserve liquide $\ge 25\%$, levier autonome limité à $1.0\times$, probabilité de ruine $\le 2\%$, validation humaine obligatoire et arrêt d'urgence `emergency_stop`), mémoire économique SQLite avec journal d'audit chaîné SHA-256 et porte de promotion/rollback des modèles entraînés.
   - **Conseil des 10 Agents Business & Processus en 13 Étapes** : `business-ceo`, `business-market-research`, `business-financial-analyst`, `business-risk-manager`, `business-entrepreneur`, `business-quant`, `business-economist`, `business-technical`, `business-critic` et `business-auditor` enregistrés dans `application/agent_registry.py` et `aurora_cli/local_mission.py`.
   - **Infrastructure Kaggle & Google Colab** : skill `.aurora/skills/kaggle-colab-compute-governor/SKILL.md` et notebook reproductible `notebooks/aurora_business_rl_training.ipynb` vérifiant les quotas GPU/TPU et les checkpoints avant tout entraînement.

3. **Architecture de génération et de synthèse de textures PBR 8K Ultra-HD (`8192×8192`) — Modules Image & 3D** :
   - **Suréchantillonnage Image 2× / 4× (4K) / 8× (8K `8192×8192`)** : `application/src/utils/upscaleImage.ts`, `application/src/hooks/useImageViewLogic.ts` et l'ensemble des vues Image (`AuroraV4ImageView.tsx`, `AuroraV1ImageView.tsx`, `AuroraV3ImageView.tsx`, `MangaImageView.tsx`, `ImageView.tsx`) prennent en charge le facteur `8` (`8192×8192`) via le graphe ComfyUI `UpscaleModelLoader (RealESRGAN_x4plus.pth)` + `ImageUpscaleWithModel` + `ImageScale (lanczos, 8192×8192)`, avec repli déterministe multi-passes ($\times 2$ progressif) et masque de netteté par luminance (Unsharp Mask Sobel).
   - **Moteur Python Image & Pipeline 3D PBR 8K** : `application/python-services/image_module_engine.py` accepte `--resolution {auto,1k,2k,4k,8k}` et génère les cartes `normal_map` (Sobel 3×3) et `roughness_map` (variance locale micro-surface) jusqu'en `8192×8192` ; `application/python-services/aurora_3d_pipeline.py` fixe la résolution de synthèse normale par défaut (`AURORA_NORMAL_RES`) à `8192`.
   - **Viewer 3D (`application/src/views/ModelView.tsx`)** : filtrage anisotrope matériel maximal (`anisotropy = 16`, `LinearMipmapLinearFilter`) activé au chargement sur toutes les textures, bouton d'action directe `✨ 8K PBR` (`_upgradeModelTexturesTo8KPbr`) synthétisant en temps réel les cartes Albedo `8192×8192`, Normal Map tangentielle Sobel et Roughness Map PBR, et télémétrie mesurée (`textureResolutionPx`, `pbrChannels`, `maxAnisotropy`) dans `Métrologie mesh` et `Composant info`.

### 17.3 Audits historiques conservés

Les cycles `audit/cycle-01`, `cycle-01-resilience`, `cycle-02-media` contiennent des preuves JSON/CSV, captures et journaux qui restent en place. Leurs quatre rapports Markdown sont archivés et synthétisés ici. Leurs scores étaient provisoires et leurs tests parfois simulés : ne pas en déduire une note actuelle de l’IA.

Les anciens rapports ont signalé notamment reprise durable, parité des médias, contraintes d’authentification et transferts. Certains correctifs sont maintenant visibles dans le code local ; le suivi actuel se fait par A01–A17 et par des tests datés, pas en répétant des numéros de ligne périmés.

<a id="documentation"></a>
## 18. Conservation documentaire et maintenance

### 18.1 Organisation retenue

Les deux documents à éditer sont **ARCHITECTURE_MAITRE.md** et **AGENTS.md** à la racine d’AuroraIA. Le premier contient architecture, analyses, propositions, index et définitions complètes. Le second impose sa lecture et les règles de rigueur.

Les fichiers Markdown exigés par le chargement des agents, les commandes, les règles locales, les métadonnées du paquet CLI et le panneau d’état distant sont des **exports de compatibilité**. Ils restent présents pour fonctionner, mais leur source est un bloc `AURORA_EXPORT` de l’annexe. Ce choix intègre aussi les instructions d’agents demandées par l’utilisateur sans les désactiver.

Exception supplémentaire : `CHANGELOG.md` reste un artefact généré depuis Git par `.claude/hooks/gen_changelog.py`, que le self-test existant compare à l’historique. Il n’est pas à maintenir manuellement ni à lire pour comprendre l’architecture ; sa suppression casserait ce contrôle sans améliorer la source documentaire.

Les documents techniques dispersés sont retirés après vérification de leur sauvegarde. Les dépendances tierces, modèles, sorties utilisateur, worktrees, copies de livraison et outils globaux ne sont pas une documentation projet concurrente et ne sont pas nettoyés par cette opération.

### 18.2 Archive et traçabilité

Archive locale de restauration : `/home/juan/consolidation-docs-2026-09-24/markdown-originaux.tar.gz`. Elle contient les 153 Markdown inventoriés, avec leur chemin relatif sous le nom du dépôt. Chaque fichier a été vérifié contre son SHA-256 avant et après archivage. Le dossier contient aussi `inventaire-docs.json`, le relevé initial du code, les états Git et les diffs préexistants. Cette archive privée n’est pas publiée.

Les anciennes propositions détaillées, notes de design, journaux d’évolution, instructions d’installation spécifiques et audits restent consultables dans cette archive. Leur texte historique n’est pas présenté comme une spécification actuelle. Le catalogue de migration se trouve à la fin de l’index.

Restauration prudente : extraire l’archive dans un répertoire vide pour consulter/comparer ; ne pas écraser les nouveaux fichiers du projet sans choisir explicitement ceux à restaurer.

### 18.3 Mise à jour

```bash
# Comparer les exports au maître ; lecture seule, code de sortie non nul si écart.
python3 scripts/documentation/doc_master.py
# Matérialiser uniquement les exports déclarés après édition du maître.
python3 scripts/documentation/doc_master.py --write
# Vérifier les empreintes des sources auditées.
python3 scripts/documentation/doc_master.py --check-code
```

Le contrôle des sources détecte les modifications des fichiers indexés ; il ne revendique pas la découverte automatique de toute nouvelle source non indexée. Après évolution, revoir les sections concernées, ajouter les nouveaux fichiers au manifeste et régénérer leurs entrées d’index. Ne pas actualiser les empreintes simplement pour faire disparaître une alerte.

Le bloc `STATUS` du README `aurora-live` appartient à l’automatisation d’état : le générateur le conserve. Ne pas y recopier une URL périmée depuis l’archive. Les exports de définition conservent leur frontmatter ; les 76 instructions existantes ne sont pas remplacées par des résumés qui en changeraient le comportement.

### 18.3.1 Actualiser le catalogue courant sans publier les brouillons

Après revue des sources et édition des sections métier, indexer seulement les fichiers autorisés de l’évolution. Exécuter `python3 scripts/documentation/architecture_catalog.py --write`, puis indexer `architecture_catalog.json` ; `python3 scripts/documentation/doc_master.py --check-code` contrôle ce même index. Les sources de `origin/main` des dépôts voisins sont utilisées si elles existent. Elles ne forment pas une transaction commune avec le dépôt principal : contrôler leur révision avant de mettre à jour le relevé. Le catalogue lui-même est exclu du hash de ses entrées pour éviter une référence récursive.

Les tests `test_architecture_catalog.py` démontrent que le code n’est pas importé, les poids ne sont pas lus et les modifications non indexées d’un fichier ne remplacent pas le blob public. `test_operation_receipts.py`, `test_generation_3d.py` et `test_engineering_insertion.py` portent les nouveaux contrats. Les scripts navigateur contrôlent les GLB réels et les appels de l’API d’insertion sur quatre formats. Le manifeste historique n’est pas remplacé silencieusement par un relevé courant pour masquer ses écarts.

### 18.4 Règle pour une future IA

Pour une demande d’analyse : lire la synthèse, la parité, les priorités et les domaines concernés ; proposer des actions fondées sur les preuves. Pour un correctif : ouvrir seulement les sources ciblées et leurs tests, comparer avec le maître, implémenter et mettre à jour les contrats concernés. Si le code contredit le document, signaler l’écart et corriger la documentation. Ne jamais prétendre avoir exécuté un test ou lu tout le code à partir de ce seul fichier.

<a id="index"></a>
## 19. Index mécanique du code et des routes

<!-- AURORA_INDEX_BEGIN -->
### 19.1 Repères de navigation

Les chemins ci-dessous désignent des fichiers existants au relevé. Les lignes sont indicatives et doivent être revérifiées après modification. `L` indique le nombre de lignes du fichier, pas une mesure de qualité.

### 19.2 Déclarations HTTP du bridge principal

| Méthodes et chemin | Source et handler |
|---|---|
| `POST /api/code/install-model` | `application/bridge_server.py` → `code_install_model` (ligne 318) |
| `GET /api/code/detect-editor` | `application/bridge_server.py` → `code_detect_editor` (ligne 356) |
| `POST /api/code/open-folder` | `application/bridge_server.py` → `code_open_folder` (ligne 366) |
| `GET /api/ext/key/status` | `application/bridge_server.py` → `ext_key_status` (ligne 596) |
| `POST /api/ext/key/generate` | `application/bridge_server.py` → `ext_key_generate` (ligne 610) |
| `POST /api/ext/key/revoke` | `application/bridge_server.py` → `ext_key_revoke` (ligne 637) |
| `GET,OPTIONS /api/ext/ping` | `application/bridge_server.py` → `ext_ping` (ligne 655) |
| `POST,OPTIONS /api/ext/chat` | `application/bridge_server.py` → `ext_chat` (ligne 667) |
| `POST,OPTIONS /api/ext/3d/generate` | `application/bridge_server.py` → `ext_3d_generate` (ligne 839) |
| `GET,OPTIONS /api/ext/3d/status/<job_id>` | `application/bridge_server.py` → `ext_3d_status` (ligne 869) |
| `POST,OPTIONS /api/ext/do` | `application/bridge_server.py` → `ext_do` (ligne 927) |
| `GET /api/3d/list` | `application/bridge_server.py` → `three_d_list` (ligne 1026) |
| `GET /api/3d/file/<path:fname>` | `application/bridge_server.py` → `three_d_file` (ligne 1066) |
| `GET,OPTIONS /aurora-api.md` | `application/bridge_server.py` → `aurora_api_doc` (ligne 1089) |
| `POST /api/3d/select-subject` | `application/routes/asset_bp_routes.py` → `three_d_select_subject` (ligne 31) |
| `GET /aurora_viewer.html` | `application/routes/asset_bp_routes.py` → `aurora_viewer_page` (ligne 73) |
| `GET /api/asset/<path:filepath>` | `application/routes/asset_bp_routes.py` → `serve_asset` (ligne 82) |
| `GET /api/download/<path:filepath>` | `application/routes/asset_bp_routes.py` → `download_asset` (ligne 106) |
| `GET /api/generated-files` | `application/routes/asset_bp_routes.py` → `list_generated_files` (ligne 121) |
| `POST /api/image/persist` | `application/routes/asset_bp_routes.py` → `persist_generated_image` (ligne 150) |
| `POST /api/cinema/storyboard` | `application/routes/cinema_bp_routes.py` → `cinema_storyboard` (ligne 277) |
| `GET /api/academy/parcours/latest` | `application/routes/cinema_bp_routes.py` → `academy_parcours_latest` (ligne 366) |
| `POST /api/cinema/sample-render` | `application/routes/cinema_bp_routes.py` → `cinema_sample_render` (ligne 381) |
| `POST /api/cinema/regenerate-shot` | `application/routes/cinema_bp_routes.py` → `cinema_regenerate_shot` (ligne 434) |
| `POST /api/cinema/selftest` | `application/routes/cinema_bp_routes.py` → `cinema_selftest` (ligne 527) |
| `POST /api/cinema/benchmark` | `application/routes/cinema_bp_routes.py` → `cinema_video_benchmark` (ligne 610) |
| `POST /api/cinema/preview-keyframes` | `application/routes/cinema_bp_routes.py` → `cinema_preview_keyframes` (ligne 669) |
| `POST /api/cinema/generate` | `application/routes/cinema_bp_routes.py` → `cinema_generate` (ligne 722) |
| `POST /api/video/render` | `application/routes/cinema_bp_routes.py` → `video_render` (ligne 788) |
| `GET /api/cinema/films` | `application/routes/cinema_bp_routes.py` → `cinema_films` (ligne 1004) |
| `GET /api/cinema/films/<film_id>/video` | `application/routes/cinema_bp_routes.py` → `cinema_film_video` (ligne 1050) |
| `GET /api/cinema/films/<film_id>/rapport` | `application/routes/cinema_bp_routes.py` → `cinema_film_rapport` (ligne 1064) |
| `GET /api/cinema/job/<job_id>` | `application/routes/cinema_bp_routes.py` → `cinema_job_status` (ligne 1079) |
| `POST /api/cinema/cancel/<job_id>` | `application/routes/cinema_bp_routes.py` → `cinema_job_cancel` (ligne 1129) |
| `GET /api/video/queue` | `application/routes/cinema_bp_routes.py` → `video_gpu_queue_status` (ligne 1135) |
| `GET /api/storage/status` | `application/routes/cinema_bp_routes.py` → `storage_status` (ligne 1184) |
| `POST /api/storage/tier` | `application/routes/cinema_bp_routes.py` → `storage_tier` (ligne 1215) |
| `POST /api/storage/stage` | `application/routes/cinema_bp_routes.py` → `storage_stage` (ligne 1225) |
| `POST /api/storage/unstage` | `application/routes/cinema_bp_routes.py` → `storage_unstage` (ligne 1233) |
| `POST /api/storage/gc` | `application/routes/cinema_bp_routes.py` → `storage_gc` (ligne 1241) |
| `POST /api/storage/purge` | `application/routes/cinema_bp_routes.py` → `storage_purge` (ligne 1252) |
| `GET /api/video/gallery` | `application/routes/cinema_bp_routes.py` → `video_gallery` (ligne 1264) |
| `GET /api/voice/library` | `application/routes/cinema_bp_routes.py` → `voice_library_list` (ligne 1327) |
| `DELETE /api/voice/library/<slug>` | `application/routes/cinema_bp_routes.py` → `voice_library_delete` (ligne 1334) |
| `POST /api/voice/library/clear` | `application/routes/cinema_bp_routes.py` → `voice_library_clear` (ligne 1351) |
| `POST /api/voice/register` | `application/routes/cinema_bp_routes.py` → `voice_register` (ligne 1368) |
| `POST /api/voice/extract` | `application/routes/cinema_bp_routes.py` → `voice_extract_async` (ligne 1441) |
| `POST /api/voice/synthesize` | `application/routes/cinema_bp_routes.py` → `voice_synthesize` (ligne 1503) |
| `GET /api/voice/check` | `application/routes/cinema_bp_routes.py` → `voice_clone_check` (ligne 1558) |
| `POST /api/voice/studio/sample` | `application/routes/cinema_bp_routes.py` → `voice_studio_upload_sample` (ligne 1594) |
| `GET /api/voice/studio/sample/<sample_id>/audio` | `application/routes/cinema_bp_routes.py` → `voice_studio_stream_sample` (ligne 1693) |
| `POST /api/voice/studio/replicate` | `application/routes/cinema_bp_routes.py` → `voice_studio_replicate` (ligne 1712) |
| `POST /api/voice/studio/sing` | `application/routes/cinema_bp_routes.py` → `voice_studio_sing` (ligne 1779) |
| `GET /api/voice/studio/music/search` | `application/routes/cinema_bp_routes.py` → `voice_studio_music_search` (ligne 1851) |
| `GET /api/voice/studio/music/track/<track_name>/audio` | `application/routes/cinema_bp_routes.py` → `voice_studio_stream_music` (ligne 1865) |
| `POST /api/voice/studio/emotion/detect` | `application/routes/cinema_bp_routes.py` → `voice_studio_detect_emotion` (ligne 1880) |
| `POST /api/voice/studio/calibrate` | `application/routes/cinema_bp_routes.py` → `voice_studio_calibrate` (ligne 1894) |
| `GET /api/voice/studio/generation/<gen_name>/audio` | `application/routes/cinema_bp_routes.py` → `voice_studio_stream_generation` (ligne 1911) |
| `GET /api/voice/studio/tree` | `application/routes/cinema_bp_routes.py` → `voice_studio_tree` (ligne 1932) |
| `GET /api/voice/studio/profiles` | `application/routes/cinema_bp_routes.py` → `voice_studio_profiles` (ligne 1944) |
| `DELETE /api/voice/studio/profile/<slug>` | `application/routes/cinema_bp_routes.py` → `voice_studio_delete_profile` (ligne 1959) |
| `POST /api/voice/studio/clean-legacy` | `application/routes/cinema_bp_routes.py` → `voice_studio_clean_legacy` (ligne 1975) |
| `GET /api/music/status` | `application/routes/cinema_bp_routes.py` → `music_status` (ligne 2212) |
| `GET /api/music/voices` | `application/routes/cinema_bp_routes.py` → `music_voice_list` (ligne 2217) |
| `POST /api/music/voices` | `application/routes/cinema_bp_routes.py` → `music_voice_import` (ligne 2235) |
| `POST /api/music/jobs` | `application/routes/cinema_bp_routes.py` → `music_create` (ligne 2299) |
| `GET /api/music/jobs/<job_id>` | `application/routes/cinema_bp_routes.py` → `music_job` (ligne 2383) |
| `GET /api/music/exports` | `application/routes/cinema_bp_routes.py` → `music_exports` (ligne 2391) |
| `GET /api/music/exports/<path:filename>` | `application/routes/cinema_bp_routes.py` → `music_export_file` (ligne 2413) |
| `POST /api/cli/register` | `application/routes/cli_bp_routes.py` → `cli_register` (ligne 125) |
| `POST /api/cli/auth` | `application/routes/cli_bp_routes.py` → `cli_auth` (ligne 166) |
| `GET /api/cli/version` | `application/routes/cli_bp_routes.py` → `cli_version` (ligne 177) |
| `GET /api/cli/status` | `application/routes/cli_bp_routes.py` → `cli_status` (ligne 185) |
| `GET /api/cli/doctor` | `application/routes/cli_bp_routes.py` → `cli_doctor` (ligne 232) |
| `POST /api/cli/session/create` | `application/routes/cli_bp_routes.py` → `cli_session_create` (ligne 284) |
| `GET /api/cli/session/list` | `application/routes/cli_bp_routes.py` → `cli_session_list` (ligne 307) |
| `GET /api/cli/session/<session_id>` | `application/routes/cli_bp_routes.py` → `cli_session_get` (ligne 324) |
| `POST /api/cli/session/<session_id>/resume` | `application/routes/cli_bp_routes.py` → `cli_session_resume` (ligne 334) |
| `DELETE /api/cli/session/<session_id>` | `application/routes/cli_bp_routes.py` → `cli_session_delete` (ligne 346) |
| `POST /api/cli/chat` | `application/routes/cli_bp_routes.py` → `cli_chat` (ligne 358) |
| `GET /api/cli/permissions` | `application/routes/cli_bp_routes.py` → `cli_permissions_get` (ligne 428) |
| `POST /api/cli/permissions` | `application/routes/cli_bp_routes.py` → `cli_permissions_set` (ligne 435) |
| `GET /api/cli/workspace` | `application/routes/cli_bp_routes.py` → `cli_workspace_get` (ligne 455) |
| `POST /api/cli/workspace` | `application/routes/cli_bp_routes.py` → `cli_workspace_set` (ligne 461) |
| `GET /api/cli/tools` | `application/routes/cli_bp_routes.py` → `cli_tools` (ligne 473) |
| `GET /api/cli/models` | `application/routes/cli_bp_routes.py` → `cli_models` (ligne 505) |
| `GET /api/cli/agents/official` | `application/routes/cli_bp_routes.py` → `cli_agents_official` (ligne 548) |
| `POST /api/cli/agents/official/<name>/disable` | `application/routes/cli_bp_routes.py` → `cli_agent_disable` (ligne 560) |
| `POST /api/cli/agents/official/<name>/enable` | `application/routes/cli_bp_routes.py` → `cli_agent_enable` (ligne 571) |
| `GET /api/cli/agents/dynamic/list` | `application/routes/cli_bp_routes.py` → `cli_dynamic_agents_list` (ligne 582) |
| `POST /api/cli/agents/dynamic/create` | `application/routes/cli_bp_routes.py` → `cli_dynamic_agent_create` (ligne 589) |
| `GET /api/cli/agents/dynamic/<agent_id>` | `application/routes/cli_bp_routes.py` → `cli_dynamic_agent_get` (ligne 614) |
| `POST /api/cli/agents/dynamic/<agent_id>/modify` | `application/routes/cli_bp_routes.py` → `cli_dynamic_agent_modify` (ligne 624) |
| `DELETE /api/cli/agents/dynamic/<agent_id>` | `application/routes/cli_bp_routes.py` → `cli_dynamic_agent_delete` (ligne 639) |
| `POST /api/cli/agents/dynamic/<agent_id>/save` | `application/routes/cli_bp_routes.py` → `cli_dynamic_agent_save` (ligne 649) |
| `GET /api/cli/mcp/list` | `application/routes/cli_bp_routes.py` → `cli_mcp_list` (ligne 691) |
| `GET /api/cli/mcp/tools` | `application/routes/cli_bp_routes.py` → `cli_mcp_tools` (ligne 699) |
| `POST /api/cli/mcp/call` | `application/routes/cli_bp_routes.py` → `cli_mcp_call` (ligne 740) |
| `GET /api/cli/skills/list` | `application/routes/cli_bp_routes.py` → `cli_skills_list` (ligne 821) |
| `POST /api/cli/skills/read` | `application/routes/cli_bp_routes.py` → `cli_skills_read` (ligne 829) |
| `POST /api/cli/skills/create` | `application/routes/cli_bp_routes.py` → `cli_skills_create` (ligne 847) |
| `POST /api/cli/skills/discover` | `application/routes/cli_bp_routes.py` → `cli_skills_discover` (ligne 884) |
| `GET /api/cli/connections/list` | `application/routes/cli_bp_routes.py` → `cli_connections_list` (ligne 919) |
| `POST /api/cli/connections/add` | `application/routes/cli_bp_routes.py` → `cli_connections_add` (ligne 933) |
| `POST /api/cli/connections/remove` | `application/routes/cli_bp_routes.py` → `cli_connections_remove` (ligne 960) |
| `POST /api/cli/connections/test` | `application/routes/cli_bp_routes.py` → `cli_connections_test` (ligne 971) |
| `GET /api/cli/artifacts/<token>` | `application/routes/cli_bp_routes.py` → `cli_artifact_download` (ligne 1026) |
| `POST /api/cli/mission/start` | `application/routes/cli_bp_routes.py` → `cli_mission_start` (ligne 1039) |
| `POST /api/cli/mission/<mission_id>/input` | `application/routes/cli_bp_routes.py` → `cli_mission_input` (ligne 1206) |
| `GET /api/cli/mission/<mission_id>/stream` | `application/routes/cli_bp_routes.py` → `cli_mission_stream` (ligne 1223) |
| `GET /api/cli/mission/<mission_id>/status` | `application/routes/cli_bp_routes.py` → `cli_mission_status` (ligne 1265) |
| `POST /api/cli/mission/<mission_id>/stop` | `application/routes/cli_bp_routes.py` → `cli_mission_stop` (ligne 1281) |
| `GET /api/comfyui/status` | `application/routes/comfy_life_bp_routes.py` → `comfyui_status` (ligne 14) |
| `POST /api/comfyui/start` | `application/routes/comfy_life_bp_routes.py` → `comfyui_start` (ligne 20) |
| `GET /api/comfyui/image` | `application/routes/comfy_life_bp_routes.py` → `comfyui_image` (ligne 31) |
| `GET,POST,PUT,DELETE /proxy/comfy/<path:path>` | `application/routes/comfy_proxy_bp_routes.py` → `comfyui_proxy` (ligne 13) |
| `GET /api/connect/targets/list` | `application/routes/connect_bp_routes.py` → `connect_targets_list` (ligne 42) |
| `POST /api/connect/targets/save` | `application/routes/connect_bp_routes.py` → `connect_targets_save` (ligne 52) |
| `POST /api/connect/targets/delete` | `application/routes/connect_bp_routes.py` → `connect_targets_delete` (ligne 77) |
| `POST /api/connect/ssh/probe` | `application/routes/connect_bp_routes.py` → `connect_ssh_probe` (ligne 110) |
| `POST /api/connect/ssh/run` | `application/routes/connect_bp_routes.py` → `connect_ssh_run` (ligne 155) |
| `POST /api/connect/ssh/upload` | `application/routes/connect_bp_routes.py` → `connect_ssh_upload` (ligne 200) |
| `POST /api/connect/ssh/keygen` | `application/routes/connect_bp_routes.py` → `connect_ssh_keygen` (ligne 269) |
| `POST /api/connect/tcp/probe` | `application/routes/connect_bp_routes.py` → `connect_tcp_probe` (ligne 295) |
| `GET /api/cowork/extension/poll` | `application/routes/cowork_ext_bp_routes.py` → `cowork_ext_poll` (ligne 77) |
| `POST /api/cowork/extension/dispatch` | `application/routes/cowork_ext_bp_routes.py` → `cowork_ext_dispatch` (ligne 106) |
| `POST /api/cowork/extension/result` | `application/routes/cowork_ext_bp_routes.py` → `cowork_ext_result` (ligne 131) |
| `GET /api/cowork/extension/await-result` | `application/routes/cowork_ext_bp_routes.py` → `cowork_ext_await` (ligne 145) |
| `POST /api/cowork/extension/inbound` | `application/routes/cowork_ext_bp_routes.py` → `cowork_ext_inbound` (ligne 161) |
| `GET /api/cowork/extension/inbound` | `application/routes/cowork_ext_bp_routes.py` → `cowork_ext_inbound_list` (ligne 172) |
| `GET /api/cowork/extension/download` | `application/routes/cowork_ext_bp_routes.py` → `cowork_ext_download` (ligne 178) |
| `GET /api/cowork/extension/list` | `application/routes/cowork_ext_bp_routes.py` → `cowork_ext_list` (ligne 203) |
| `GET /api/cowork/extension/status` | `application/routes/cowork_ext_bp_routes.py` → `cowork_ext_status` (ligne 215) |
| `GET /api/cowork/extension/version` | `application/routes/cowork_ext_bp_routes.py` → `cowork_ext_version` (ligne 236) |
| `GET /api/_dev/status` | `application/routes/cowork_ext_bp_routes.py` → `dev_status` (ligne 294) |
| `POST /api/_dev/reload` | `application/routes/cowork_ext_bp_routes.py` → `dev_reload_endpoint` (ligne 311) |
| `GET /api/warmup/status` | `application/routes/cowork_ext_bp_routes.py` → `warmup_status` (ligne 465) |
| `POST /api/warmup/restart` | `application/routes/cowork_ext_bp_routes.py` → `warmup_restart` (ligne 524) |
| `GET /api/cowork/extension/install-md` | `application/routes/cowork_ext_bp_routes.py` → `cowork_ext_install_md` (ligne 713) |
| `GET /api/picker/explain` | `application/routes/cowork_ext_bp_routes.py` → `picker_explain` (ligne 1356) |
| `GET /api/warmup/health` | `application/routes/cowork_ext_bp_routes.py` → `warmup_health` (ligne 1425) |
| `GET /api/picker/history` | `application/routes/cowork_ext_bp_routes.py` → `picker_history` (ligne 1513) |
| `POST /api/picker/history/clear` | `application/routes/cowork_ext_bp_routes.py` → `picker_history_clear` (ligne 1530) |
| `GET /api/picker/history/stats` | `application/routes/cowork_ext_bp_routes.py` → `picker_history_stats` (ligne 1580) |
| `GET /api/picker/history/kinds` | `application/routes/cowork_ext_bp_routes.py` → `picker_history_kinds` (ligne 1742) |
| `GET /api/picker/history/distinct-models` | `application/routes/cowork_ext_bp_routes.py` → `picker_history_distinct_models` (ligne 1779) |
| `GET /api/picker/history/by-model` | `application/routes/cowork_ext_bp_routes.py` → `picker_history_by_model` (ligne 1856) |
| `GET /api/picker/history/by-reason` | `application/routes/cowork_ext_bp_routes.py` → `picker_history_by_reason` (ligne 1940) |
| `GET /api/picker/history/timeline` | `application/routes/cowork_ext_bp_routes.py` → `picker_history_timeline` (ligne 2042) |
| `GET /api/picker/history/timeline/summary` | `application/routes/cowork_ext_bp_routes.py` → `picker_history_timeline_summary` (ligne 2749) |
| `GET /api/picker/history/by-model-and-reason` | `application/routes/cowork_ext_bp_routes.py` → `picker_history_by_model_and_reason` (ligne 2819) |
| `GET /api/picker/history/intersections` | `application/routes/cowork_ext_bp_routes.py` → `picker_history_intersections` (ligne 2941) |
| `GET /api/picker/history/cells/empty` | `application/routes/cowork_ext_bp_routes.py` → `picker_history_cells_empty` (ligne 3050) |
| `GET /api/picker/history/coverage` | `application/routes/cowork_ext_bp_routes.py` → `picker_history_coverage` (ligne 3168) |
| `GET /api/picker/history/coverage/global` | `application/routes/cowork_ext_bp_routes.py` → `picker_history_coverage_global` (ligne 3288) |
| `GET /api/picker/history/coverage/timeline` | `application/routes/cowork_ext_bp_routes.py` → `picker_history_coverage_timeline` (ligne 3454) |
| `GET /api/picker/history/coverage/heatmap` | `application/routes/cowork_ext_bp_routes.py` → `picker_history_coverage_heatmap` (ligne 3599) |
| `POST /api/picker/history/replay` | `application/routes/cowork_ext_bp_routes.py` → `picker_history_replay` (ligne 3754) |
| `POST /api/cowork/extract-structured` | `application/routes/cowork_ext_bp_routes.py` → `cowork_extract_structured` (ligne 3850) |
| `GET /api/cowork/extraction-stats` | `application/routes/cowork_ext_bp_routes.py` → `cowork_extraction_stats` (ligne 4253) |
| `POST /api/cowork/dual-signal-event` | `application/routes/cowork_ext_bp_routes.py` → `cowork_dual_signal_event` (ligne 4450) |
| `GET /api/cowork/dual-signal-stats` | `application/routes/cowork_ext_bp_routes.py` → `cowork_dual_signal_stats` (ligne 4485) |
| `GET /api/cowork/dual-signal-effective` | `application/routes/cowork_ext_bp_routes.py` → `cowork_dual_signal_effective` (ligne 4563) |
| `POST /api/cowork/dual-signal-reset` | `application/routes/cowork_ext_bp_routes.py` → `cowork_dual_signal_reset` (ligne 4636) |
| `POST /api/cowork/trend-signal-reset` | `application/routes/cowork_ext_bp_routes.py` → `cowork_trend_signal_reset` (ligne 4698) |
| `POST /api/cowork/trend-signal-event` | `application/routes/cowork_ext_bp_routes.py` → `cowork_trend_signal_event` (ligne 4762) |
| `GET /api/cowork/trend-signal-stats` | `application/routes/cowork_ext_bp_routes.py` → `cowork_trend_signal_stats` (ligne 4795) |
| `GET /api/cowork/browsers/detect` | `application/routes/cowork_ext_bp_routes.py` → `cowork_browsers_detect` (ligne 4859) |
| `POST /api/cowork/mobile/inbound` | `application/routes/cowork_ext_bp_routes.py` → `cowork_mobile_inbound` (ligne 4953) |
| `GET /api/cowork/mobile/events` | `application/routes/cowork_ext_bp_routes.py` → `cowork_mobile_events` (ligne 4965) |
| `POST /api/cowork/mobile/dispatch` | `application/routes/cowork_ext_bp_routes.py` → `cowork_mobile_dispatch` (ligne 4972) |
| `GET /api/cowork/mobile/poll` | `application/routes/cowork_ext_bp_routes.py` → `cowork_mobile_poll` (ligne 4986) |
| `POST /api/cowork/mobile/result` | `application/routes/cowork_ext_bp_routes.py` → `cowork_mobile_result` (ligne 5000) |
| `GET /api/cowork/read` | `application/routes/cowork_file_bp_routes.py` → `cowork_read_file` (ligne 52) |
| `POST /api/cowork/write` | `application/routes/cowork_file_bp_routes.py` → `cowork_write_file` (ligne 73) |
| `POST /api/cowork/delete` | `application/routes/cowork_file_bp_routes.py` → `cowork_delete_path` (ligne 96) |
| `POST /api/cowork/session/create` | `application/routes/cowork_file_bp_routes.py` → `cowork_session_create` (ligne 157) |
| `GET /api/cowork/session/list` | `application/routes/cowork_file_bp_routes.py` → `cowork_session_list` (ligne 178) |
| `POST /api/cowork/session/write` | `application/routes/cowork_file_bp_routes.py` → `cowork_session_write` (ligne 202) |
| `GET /api/cowork/session/read` | `application/routes/cowork_file_bp_routes.py` → `cowork_session_read` (ligne 235) |
| `GET /api/cowork/session/list_files` | `application/routes/cowork_file_bp_routes.py` → `cowork_session_list_files` (ligne 264) |
| `POST /api/cowork/session/remove` | `application/routes/cowork_file_bp_routes.py` → `cowork_session_remove` (ligne 280) |
| `POST /api/cowork/session/cleanup` | `application/routes/cowork_file_bp_routes.py` → `cowork_session_cleanup` (ligne 300) |
| `GET /api/fs/workspace-path` | `application/routes/fs_bp_routes.py` → `fs_workspace_path` (ligne 13) |
| `POST /api/fs/exists` | `application/routes/fs_bp_routes.py` → `fs_exists` (ligne 18) |
| `POST /api/fs/mkdir` | `application/routes/fs_bp_routes.py` → `fs_mkdir` (ligne 24) |
| `POST /api/fs/read-text` | `application/routes/fs_bp_routes.py` → `fs_read_text` (ligne 31) |
| `POST /api/fs/write-text` | `application/routes/fs_bp_routes.py` → `fs_write_text` (ligne 41) |
| `POST /api/fs/write-binary` | `application/routes/fs_bp_routes.py` → `fs_write_binary` (ligne 52) |
| `POST /api/fs/read-binary` | `application/routes/fs_bp_routes.py` → `fs_read_binary` (ligne 63) |
| `POST /api/fs/remove-dir` | `application/routes/fs_bp_routes.py` → `fs_remove_dir` (ligne 73) |
| `POST /api/fs/list` | `application/routes/fs_bp_routes.py` → `fs_list_dir` (ligne 93) |
| `GET /api/hardware` | `application/routes/hardware_bp_routes.py` → `hardware` (ligne 14) |
| `GET /api/runtime/inspect` | `application/routes/hardware_bp_routes.py` → `runtime_inspect` (ligne 48) |
| `GET /api/runtime/privilege` | `application/routes/hardware_bp_routes.py` → `runtime_privilege` (ligne 84) |
| `POST /api/runtime/prepare-model` | `application/routes/hardware_bp_routes.py` → `prepare_model` (ligne 89) |
| `POST /api/cowork/iot/mqtt` | `application/routes/iot_bp_routes.py` → `cowork_iot_mqtt` (ligne 13) |
| `POST /api/cowork/iot/tuya` | `application/routes/iot_bp_routes.py` → `cowork_iot_tuya` (ligne 88) |
| `GET /api/ollama/models` | `application/routes/ollama_enh_bp_routes.py` → `ollama_models` (ligne 13) |
| `POST /api/ollama/pull` | `application/routes/ollama_enh_bp_routes.py` → `ollama_pull` (ligne 35) |
| `GET /api/ollama/tags` | `application/routes/ollama_list_bp_routes.py` → `ollama_tags` (ligne 13) |
| `POST /api/cowork/db/sql` | `application/routes/postgres_bp_routes.py` → `cowork_db_sql` (ligne 13) |
| `POST /api/python/run-async` | `application/routes/python_bp_routes.py` → `python_run_async` (ligne 830) |
| `GET,HEAD /api/ping` | `application/routes/python_bp_routes.py` → `python_bridge_ping` (ligne 863) |
| `GET /api/health` | `application/routes/python_bp_routes.py` → `python_bridge_health` (ligne 872) |
| `GET,POST /api/conformance` | `application/routes/python_bp_routes.py` → `aurora_conformance` (ligne 905) — 61 mesures comportementales : 55 TS (voix, cyber, cowork, code, image, conversation, apprentissage, dessin, mémoire, character forge, anim) + 6 Python 3D (anim/mouvement/qualité/couleur/reprise/sérialisation). |
| `GET,POST /api/architecture` | `application/routes/python_bp_routes.py` → `aurora_architecture` (ligne 1009) |
| `GET,POST /api/expertise` | `application/routes/python_bp_routes.py` → `aurora_expertise` (ligne 1033) |
| `GET /api/tunnel/url` | `application/routes/python_bp_routes.py` → `tunnel_url` (ligne 1127) |
| `GET /api/python/job/<job_id>` | `application/routes/python_bp_routes.py` → `python_job_status` (ligne 1212) |
| `POST /api/python/cancel/<job_id>` | `application/routes/python_bp_routes.py` → `python_job_cancel` (ligne 1230) |
| `POST /api/python/run` | `application/routes/python_bp_routes.py` → `python_run` (ligne 1236) |
| `POST /api/command/run` | `application/routes/python_bp_routes.py` → `command_run` (ligne 1262) |
| `POST /api/command/spawn` | `application/routes/python_bp_routes.py` → `command_spawn` (ligne 1285) |
| `GET /api/python/progress` | `application/routes/python_prog_bp_routes.py` → `python_progress` (ligne 79) |
| `POST /api/code/repo/pick` | `application/routes/repo_bp_routes.py` → `code_repo_pick` (ligne 66) |
| `POST /api/code/repo/scan` | `application/routes/repo_bp_routes.py` → `code_repo_scan` (ligne 92) |
| `POST /api/code/repo/write` | `application/routes/repo_bp_routes.py` → `code_repo_write` (ligne 184) |
| `POST /api/code/repo/git` | `application/routes/repo_bp_routes.py` → `code_repo_git_info` (ligne 242) |
| `POST /api/code/repo/install` | `application/routes/repo_bp_routes.py` → `code_repo_install` (ligne 264) |
| `GET,POST,PUT,DELETE /proxy/ollama/<path:path>` | `application/routes/repo_bp_routes.py` → `ollama_proxy` (ligne 316) |
| `POST /api/ollama/chat` | `application/routes/repo_bp_routes.py` → `ollama_chat` (ligne 324) |
| `POST /api/cowork/storage/s3` | `application/routes/s3_bp_routes.py` → `cowork_storage_s3` (ligne 13) |
| `GET /api/services/status` | `application/routes/status_bp_routes.py` → `services_status` (ligne 13) |
| `GET /api/system/info` | `application/routes/sysinfo_bp_routes.py` → `system_info` (ligne 13) |
| `POST /api/upload` | `application/routes/upload_bp_routes.py` → `upload_file` (ligne 13) |
| `GET /api/admin/status` | `application/routes/vite_bp_routes.py` → `admin_status` (ligne 149) |
| `POST,GET /api/admin/restart-bridge` | `application/routes/vite_bp_routes.py` → `admin_restart_bridge` (ligne 255) |
| `POST /api/3d/motion-compile` | `application/routes/vite_bp_routes.py` → `three_d_motion_compile` (ligne 277) |
| `POST /api/3d/motion-resolve-prompt` | `application/routes/vite_bp_routes.py` → `three_d_motion_resolve_prompt` (ligne 308) |
| `GET /api/3d/motion-parser-self-test` | `application/routes/vite_bp_routes.py` → `three_d_motion_parser_self_test` (ligne 339) |
| `GET /api/3d/motion-self-test` | `application/routes/vite_bp_routes.py` → `three_d_motion_self_test` (ligne 359) |
| `GET /api/3d/pipeline-status` | `application/routes/vite_bp_routes.py` → `three_d_pipeline_status` (ligne 385) |
| `POST /api/3d/regression-suite` | `application/routes/vite_bp_routes.py` → `three_d_regression_suite` (ligne 432) |
| `POST /api/3d/mesh-sharpen` | `application/routes/vite_bp_routes.py` → `three_d_mesh_sharpen` (ligne 545) |
| `POST /api/3d/run-pipeline` | `application/routes/vite_bp_routes.py` → `three_d_run_pipeline` (ligne 615) |
| `POST /api/3d/compose-scene` | `application/routes/vite_bp_routes.py` → `three_d_compose_scene` (ligne 730) |
| `POST /api/code/visual-audit` | `application/routes/vite_bp_routes.py` → `code_visual_audit` (ligne 1173) |
| `POST /api/code/simulation-lab` | `application/routes/vite_bp_routes.py` → `code_simulation_lab` (ligne 1229) |
| `POST /api/code/tooling-eval` | `application/routes/vite_bp_routes.py` → `code_tooling_eval` (ligne 1279) |
| `POST /api/code/assets/generate` | `application/routes/vite_bp_routes.py` → `code_assets_generate` (ligne 1325) |
| `GET /api/code/assets/file/<path:asset_path>` | `application/routes/vite_bp_routes.py` → `code_assets_file` (ligne 1399) |
| `POST /api/code/generate/stream` | `application/routes/vite_bp_routes.py` → `code_generate_stream` (ligne 1417) |
| `POST /api/aurora/<module>/<action>` | `application/routes/vite_bp_routes.py` → `aurora_module_dispatch` (ligne 1542) |
| `GET /api/3d/motion-parity` | `application/routes/vite_bp_routes.py` → `three_d_motion_parity` (ligne 1575) |
| `GET /api/3d/run-index` | `application/routes/vite_bp_routes.py` → `three_d_run_index` (ligne 1604) |
| `GET /api/3d/score-history` | `application/routes/vite_bp_routes.py` → `three_d_score_history` (ligne 1640) |
| `POST /api/3d/mesh-compare` | `application/routes/vite_bp_routes.py` → `three_d_mesh_compare` (ligne 1696) |
| `POST /api/3d/viewer-html` | `application/routes/vite_bp_routes.py` → `three_d_viewer_html` (ligne 1753) |
| `GET /draco/<path:relpath>` | `application/routes/vite_bp_routes.py` → `serve_draco_static` (ligne 1815) |
| `GET /api/agents/list` | `application/routes/vite_bp_routes.py` → `agents_list` (ligne 1862) |
| `GET /api/agents/<name>` | `application/routes/vite_bp_routes.py` → `agents_get` (ligne 1904) |
| `POST /api/3d/auto-rescue` | `application/routes/vite_bp_routes.py` → `three_d_auto_rescue` (ligne 1930) |
| `POST /api/3d/bake-colors` | `application/routes/vite_bp_routes.py` → `three_d_bake_colors` (ligne 2001) |
| `POST /api/3d/color-diagnostic` | `application/routes/vite_bp_routes.py` → `three_d_color_diagnostic` (ligne 2067) |
| `POST /api/3d/auto-validate` | `application/routes/vite_bp_routes.py` → `three_d_auto_validate` (ligne 2127) |
| `POST /api/3d/mesh-score` | `application/routes/vite_bp_routes.py` → `three_d_mesh_score` (ligne 2186) |
| `GET /api/agents/watchdog` | `application/routes/vite_bp_routes.py` → `agents_watchdog` (ligne 2236) |
| `GET /api/agents/health` | `application/routes/vite_bp_routes.py` → `agents_health` (ligne 2290) |
| `GET /api/agents/dispatches` | `application/routes/vite_bp_routes.py` → `agents_dispatches` (ligne 2327) |
| `GET /api/agents/coverage` | `application/routes/vite_bp_routes.py` → `agents_coverage` (ligne 2375) |
| `GET /api/agents/metrics` | `application/routes/vite_bp_routes.py` → `agents_metrics` (ligne 2405) |
| `POST /api/3d/route-test` | `application/routes/vite_bp_routes.py` → `three_d_route_test` (ligne 2437) |
| `POST /api/3d/motion-intent` | `application/routes/vite_bp_routes.py` → `three_d_motion_intent` (ligne 2498) |
| `POST /api/3d/custom-motion` | `application/routes/vite_bp_routes.py` → `three_d_custom_motion` (ligne 2556) |
| `POST /api/3d/auto-motion-bake` | `application/routes/vite_bp_routes.py` → `three_d_auto_motion_bake` (ligne 2632) |
| `POST,GET /api/admin/git-pull` | `application/routes/vite_bp_routes.py` → `admin_git_pull` (ligne 2783) |
| `POST,GET /api/admin/restart-vite` | `application/routes/vite_bp_routes.py` → `admin_restart_vite` (ligne 2919) |
| `GET,POST,PUT,DELETE,PATCH,HEAD,OPTIONS /` | `application/routes/vite_bp_routes.py` → `vite_root` (ligne 3109) |
| `GET,POST,PUT,DELETE,PATCH,HEAD,OPTIONS /<path:path>` | `application/routes/vite_bp_routes.py` → `vite_catchall` (ligne 3216) |
| `POST /api/voice/stt` | `application/routes/voice_bp_routes.py` → `voice_stt` (ligne 13) |
| `POST /api/voice/tts` | `application/routes/voice_bp_routes.py` → `voice_tts` (ligne 35) |
| `GET /api/voice/tts-audio` | `application/routes/voice_bp_routes.py` → `serve_tts_audio` (ligne 125) |
| `GET /api/voice/tts-video` | `application/routes/voice_bp_routes.py` → `serve_tts_video` (ligne 149) |
| `GET /api/voice/talking-head/check` | `application/routes/voice_bp_routes.py` → `talking_head_check` (ligne 158) |
| `POST /api/voice/talking-head/idle` | `application/routes/voice_bp_routes.py` → `talking_head_idle` (ligne 181) |
| `GET /api/voice/idle-video` | `application/routes/voice_bp_routes.py` → `serve_idle_video` (ligne 227) |
| `POST /api/calendar/fetch-ics` | `application/routes/voice_bp_routes.py` → `calendar_fetch_ics` (ligne 238) |
| `POST /api/ent/harvest` | `application/routes/voice_bp_routes.py` → `ent_harvest` (ligne 313) |
| `GET /api/ent/list` | `application/routes/voice_bp_routes.py` → `ent_list` (ligne 357) |
| `GET /api/ent/get` | `application/routes/voice_bp_routes.py` → `ent_get` (ligne 402) |
| `POST /api/ent/native/run` | `application/routes/voice_bp_routes.py` → `ent_native_run` (ligne 484) |
| `POST /api/ent/discover-school` | `application/routes/voice_bp_routes.py` → `ent_discover_pronote` (ligne 577) |
| `POST /api/ent/discover-pronote` | `application/routes/voice_bp_routes.py` → `ent_discover_pronote` (ligne 577) |
| `POST /api/ent/analyze-dom` | `application/routes/voice_bp_routes.py` → `ent_analyze_dom` (ligne 785) |
| `GET /api/voice/stt-info` | `application/routes/voice_bp_routes.py` → `voice_stt_info` (ligne 920) |
| `GET /api/voice/personas` | `application/routes/voice_bp_routes.py` → `voice_personas` (ligne 935) |
| `POST /api/web/action` | `application/routes/web_action_bp_routes.py` → `web_action` (ligne 13) |
| `POST /api/web/search` | `application/routes/web_search_bp_routes.py` → `web_search` (ligne 13) |
| `POST /api/web/download` | `application/routes/web_search_bp_routes.py` → `web_download` (ligne 63) |
| `POST /api/web/extract` | `application/routes/web_search_bp_routes.py` → `web_extract` (ligne 135) |
| `POST /api/web/images` | `application/routes/web_search_bp_routes.py` → `web_images` (ligne 157) |
| `POST /api/brand/enrich` | `application/routes/web_search_bp_routes.py` → `brand_enrich` (ligne 589) |
| `POST /api/web/image` | `application/routes/web_search_bp_routes.py` → `web_image_single` (ligne 680) |

### 19.3 Services d’entraînement et commandes natives

Les routes ci-dessous appartiennent à leurs services propres ; ne pas les confondre avec le bridge principal.

**`auto_rl/integration.py`**
- `GET /api/training/status` → `training_status`
- `GET /api/training/ui` → `training_ui`
- `GET /api/training/dashboard-extras.js` → `training_dashboard_extras`
- `POST /api/training/control/<action>` → `training_control`
- `POST /api/training/selection` → `training_selection`
- `GET /api/training/samples/<run_id>` → `training_samples`
- `GET /api/training/samples/<run_id>/asset` → `training_sample`
- `GET /api/training/viewer-lib/<path:name>` → `training_viewer_lib`
- `GET /api/training/diagnostic/<run_id>` → `training_diagnostic`
- `GET /api/training/runs/<run_id>/<artifact>` → `training_run_artifact`
- `POST /api/training/media` → `training_media`
- `GET /api/training/parents/<module>` → `training_parents`
- `POST /api/training/reference` → `training_reference`
- `GET /api/training/review/<run_id>` → `training_review`
- `GET /api/training/review/<run_id>/asset` → `training_review_asset`
- `GET /api/training/artifact/<path:name>` → `training_artifact`
- `GET /api/training/models` → `training_models`
- `POST /api/training/image-workflow` → `image_workflow`
- `GET,POST /proxy/trained/<path:path>` → `trained_proxy`

**`auto_rl/serve.py`**
- `GET /api/tags` → `tags`
- `GET /health` → `health`
- `POST /api/media/generate` → `media_generate`
- `POST /api/show` → `show`
- `POST /api/chat` → `chat`
- `POST /api/generate` → `chat`

#### Autres surfaces HTTP distinctes

Ces déclarations appartiennent aux variantes cloud/mobile ou au tableau de pilotage, pas au bridge local enregistré sur 3001.

| Service | Méthodes et chemin | Handler |
|---|---|---|
| `application/cloud/cloud_bridge.py` | `GET /api/python/progress` | `get_progress` |
| `application/cloud/cloud_bridge.py` | `GET /api/hardware` | `get_hardware` |
| `application/cloud/cloud_bridge.py` | `GET /api/cloud/tier` | `get_cloud_tier` |
| `application/cloud/cloud_bridge.py` | `POST /api/python/run` | `run_python_script` |
| `application/cloud/cloud_bridge.py` | `POST /api/command/run` | `run_command` |
| `application/cloud/cloud_bridge.py` | `POST /api/command/spawn` | `spawn_command` |
| `application/cloud/cloud_bridge.py` | `POST /api/fs/exists` | `fs_exists` |
| `application/cloud/cloud_bridge.py` | `POST /api/fs/mkdir` | `fs_mkdir` |
| `application/cloud/cloud_bridge.py` | `POST /api/fs/read-text` | `fs_read_text` |
| `application/cloud/cloud_bridge.py` | `POST /api/fs/write-text` | `fs_write_text` |
| `application/cloud/cloud_bridge.py` | `POST /api/fs/write-binary` | `fs_write_binary` |
| `application/cloud/cloud_bridge.py` | `POST /api/fs/read-binary` | `fs_read_binary` |
| `application/cloud/cloud_bridge.py` | `GET /api/fs/workspace-path` | `get_workspace_path` |
| `application/cloud/cloud_bridge.py` | `POST /api/voice/stt` | `voice_stt` |
| `application/cloud/cloud_bridge.py` | `POST /api/voice/tts` | `voice_tts` |
| `application/cloud/cloud_bridge.py` | `POST /api/web/search` | `web_search` |
| `application/cloud/cloud_bridge.py` | `POST /api/web/image` | `web_image` |
| `application/cloud/cloud_bridge.py` | `GET /api/services/status` | `services_status` |
| `application/cloud/cloud_bridge.py` | `GET /api/comfyui/status` | `comfyui_status` |
| `application/cloud/cloud_bridge.py` | `POST /api/comfyui/start` | `comfyui_start` |
| `application/cloud/cloud_bridge.py` | `POST /api/runtime/ensure-service` | `runtime_ensure_service` |
| `application/cloud/cloud_bridge.py` | `POST /api/runtime/prepare-model` | `runtime_prepare_model` |
| `application/cloud/cloud_bridge.py` | `GET /api/runtime/inspect` | `runtime_inspect` |
| `application/cloud/cloud_bridge.py` | `GET /api/runtime/privilege` | `runtime_privilege` |
| `application/cloud/cloud_bridge.py` | `GET /api/asset/{path:path}` | `serve_asset` |
| `application/cloud/cloud_bridge.py` | `GET /api/download/list` | `list_results` |
| `application/cloud/cloud_bridge.py` | `GET /api/download/{category}/{filename}` | `download_result` |
| `application/cloud/cloud_bridge.py` | `GET /api/health` | `health` |

Commandes Tauri déclarées dans `application/src-tauri/src/commands.rs` :

`ollama_chat`, `ollama_generate`, `ollama_list_models`, `ollama_pull_model`, `comfyui_request`, `comfyui_queue_prompt`, `comfyui_get_history`, `comfyui_get_image`, `detect_hardware`, `inspect_host_resources`, `get_host_privilege_status`, `linux_runtime_check`, `linux_runtime_install_missing`, `restart_application_as_admin`, `run_python_script`, `run_workspace_command`, `spawn_workspace_command_detached`, `check_service_status`, `get_workspace_path`, `fs_exists`, `fs_mkdir`, `fs_read_text`, `fs_write_text`, `fs_write_binary`, `fs_read_binary`, `fs_remove_dir_all`, `fs_list_dir`, `runtime_inspect_services`, `runtime_ensure_service`, `runtime_ensure_ollama_model_available`, `runtime_prepare_ollama_model`, `runtime_release_service`, `agent_pipeline_init`, `agent_pipeline_update`, `agent_pipeline_get_prompt`, `agent_pipeline_snapshot`, `execute_and_capture_error`

### 19.4 Catalogue des sources par répertoire

Cet inventaire permet de localiser les implémentations, tests et outils ; il ne prétend pas décrire chaque algorithme. Les fichiers procéduraux, patchs, sauvegardes et tests restent explicitement dans leurs répertoires. Les définitions d’agents, ignorées par Git, sont dans l’annexe suivante.

<details><summary>AuroraIA/. — 16 fichiers</summary>

```text
aurora_agi_daemon.py  (102 L)
aurora_cli.py  (30 L)
bridge_doctor.py  (284 L)
cycle_app.py  (274 L)
package.json  (13 L)
patch_routes.py  (63 L)
restart_bridge.sh  (7 L)
restart_tunnel.py  (177 L)
start-aurora.bat  (87 L)
start-aurora.sh  (240 L)
start_bridge_now.sh  (6 L)
test_cli_local.py  (54 L)
test_ipc.py  (5 L)
update-aurora-prod.bat  (102 L)
update-aurora.bat  (56 L)
workflow_world_mirror_preview.json  (68 L)
```

</details>

<details><summary>AuroraIA/_design/aurora_design_lib — 1 fichiers</summary>

```text
tokens.css  (157 L)
```

</details>

<details><summary>AuroraIA/_design/aurora_design_lib/lib — 1 fichiers</summary>

```text
tokens.css  (157 L)
```

</details>

<details><summary>AuroraIA/_design/ds2/mobile-final — 1 fichiers</summary>

```text
grimoire.css  (728 L)
```

</details>

<details><summary>AuroraIA/_dev — 1 fichiers</summary>

```text
uplift_report.json  (287 L)
```

</details>

<details><summary>AuroraIA/agi_core — 8 fichiers</summary>

```text
bus.py  (116 L)
consciousness.py  (74 L)
explorer.py  (26 L)
llm_gateway.py  (92 L)
memory.py  (43 L)
mission_agent.py  (360 L)
payload_manager.py  (39 L)
swarm.py  (155 L)
```

</details>

<details><summary>AuroraIA/application — 20 fichiers</summary>

```text
AUDIT_MODULE_CODE_data.json  (3225 L)
VERIFICATION_REFONTE_CODE_data.json  (1605 L)
aurora_native_mcp.py  (58 L)
bridge_server.py  (1338 L)
cli_artifacts.py  (52 L)
comfy_runtime.py  (38 L)
package.json  (81 L)
scan_ports.py  (47 L)
test_bridge_dual_signal.py  (229 L)
test_bridge_dual_signal_effective.py  (199 L)
test_bridge_extract_headers.py  (192 L)
test_bridge_extraction_stats.py  (438 L)
test_bridge_host_yield_delta.py  (277 L)
test_bridge_v82m7_trend_and_reset.py  (256 L)
test_bridge_v82m9_trend_reset_and_ttl.py  (242 L)
test_cli_mission_events.py  (117 L)
tsconfig.json  (23 L)
tsconfig.node.json  (15 L)
vite.config.ts  (232 L)
vite.smoke.config.ts  (20 L)
```

</details>

<details><summary>AuroraIA/application/aurora-connect-extension — 5 fichiers</summary>

```text
background.js  (388 L)
content.js  (50 L)
manifest.json  (53 L)
options.js  (48 L)
popup.js  (50 L)
```

</details>

<details><summary>AuroraIA/application/bridge_state — 1 fichiers</summary>

```text
brand_enrich_cache.json  (336 L)
```

</details>

<details><summary>AuroraIA/application/cloud — 3 fichiers</summary>

```text
bootstrap_runpod_a100.sh  (101 L)
cloud_bridge.py  (1005 L)
start.sh  (356 L)
```

</details>

<details><summary>AuroraIA/application/config — 2 fichiers</summary>

```text
storage_manifest.json  (66 L)
video_model_strategy.json  (210 L)
```

</details>

<details><summary>AuroraIA/application/extension — 9 fichiers</summary>

```text
background.js  (1127 L)
content-autologin.js  (203 L)
content-scrape.js  (553 L)
content.js  (50 L)
manifest.json  (68 L)
options.js  (48 L)
popup-credentials.js  (145 L)
popup.js  (235 L)
vault.js  (204 L)
```

</details>

<details><summary>AuroraIA/application/mobile — 1 fichiers</summary>

```text
aurora-ios-shortcuts.json  (108 L)
```

</details>

<details><summary>AuroraIA/application/public — 3 fichiers</summary>

```text
aurora-embed.js  (208 L)
basis_transcoder.js  (19 L)
sw.js  (34 L)
```

</details>

<details><summary>AuroraIA/application/public/aurora-team — 1 fichiers</summary>

```text
manifest.json  (18 L)
```

</details>

<details><summary>AuroraIA/application/public/draco — 2 fichiers</summary>

```text
draco_decoder.js  (34 L)
draco_wasm_wrapper.js  (117 L)
```

</details>

<details><summary>AuroraIA/application/public/draco/gltf — 2 fichiers</summary>

```text
draco_decoder.js  (33 L)
draco_wasm_wrapper.js  (116 L)
```

</details>

<details><summary>AuroraIA/application/python-services — 623 fichiers</summary>

```text
_bl_compat_startup.py  (54 L)
add_cyber_matrix_and_soften_ears.py  (67 L)
anim_frames_probe.py  (83 L)
anim_metrics.py  (1354 L)
anki_export.py  (139 L)
apply_mega_decal_flawless.py  (304 L)
apply_perfect_metis_color_transfer.py  (38 L)
apply_pro_tshirt_blender.py  (236 L)
apply_torso_decal.py  (204 L)
apply_torso_decal_perfect.py  (242 L)
apply_vector_decals.py  (236 L)
atlas_dilate.py  (179 L)
attach_5finger_hands.py  (168 L)
aurora_3d_mcp.py  (794 L)
aurora_3d_pipeline.py  (6273 L)
aurora_3d_viewer.py  (599 L)
aurora_cleanup_outputs.py  (154 L)
aurora_output_paths.py  (196 L)
auto_rescue_mesh.py  (599 L)
auto_tag_images.py  (109 L)
auto_validate_mesh.py  (181 L)
bac_resources.py  (287 L)
bake_ao_map.py  (452 L)
bake_dual_projection.py  (202 L)
bake_flawless_master.py  (205 L)
bake_high_definition_character.py  (236 L)
bake_normal_map.py  (233 L)
bake_perfect_master.py  (205 L)
bake_pixar_head_master_texture.py  (32 L)
bake_solid_master_glb.py  (229 L)
bake_spatial_reference_maps.py  (76 L)
bake_to_texture.py  (303 L)
bake_vertex_colors.py  (252 L)
batch_3d_pipeline_runner.py  (152 L)
birefnet_clean_mask.py  (30 L)
blender_bridge.py  (3990 L)
blender_render_benchmark.py  (127 L)
blender_uv_projector.py  (214 L)
bridge_wrist_seam.py  (29 L)
build_complete_master_scene.py  (625 L)
build_faithful_portrait_3d.py  (148 L)
build_female_avatar_masterpiece.py  (575 L)
build_final_flawless_character.py  (361 L)
build_flawless_ai_production_scene.py  (457 L)
build_flawless_sleeve_and_arms.py  (187 L)
build_flawless_two_generation_scene.py  (678 L)
build_guild_hall_authentic_final.py  (291 L)
build_guild_hall_expert_aaa.py  (256 L)
build_guild_hall_masterpiece_v2.py  (306 L)
build_guild_hall_masterpiece_v3.py  (272 L)
build_guild_hall_standalone_masterpiece.py  (196 L)
build_living_creature_scene.py  (543 L)
build_magnolia_fairy_tail_city.py  (567 L)
build_magnolia_masterpiece_realistic.py  (820 L)
build_master_living_creature_scene.py  (561 L)
build_master_pro_glb.py  (297 L)
build_masterpiece_production.py  (570 L)
build_mesh_metis.py  (189 L)
build_perfect_five_finger_hands.py  (96 L)
build_perfect_mega_glb.py  (234 L)
build_perfect_metis_caricature.py  (190 L)
build_perfect_metis_character.py  (224 L)
build_perfect_multi_material_perso.py  (351 L)
build_proportional_unified_arms.py  (181 L)
build_pure_caricature_master.py  (304 L)
build_pure_caricature_model.py  (389 L)
build_seamless_caricature_arms.py  (195 L)
build_seamless_master_glb.py  (234 L)
build_stylized_caricature_hands.py  (125 L)
build_ultimate_caricature_masterpiece.py  (539 L)
build_unified_arms_and_hands.py  (214 L)
cache_paths.py  (234 L)
character_research.py  (358 L)
check_arm_color.py  (15 L)
clean_and_dilate_atlas.py  (44 L)
clean_base_torso.py  (46 L)
clean_ear_redness_final.py  (20 L)
clean_face_texture.py  (49 L)
clean_single_building_crop.py  (23 L)
color_texture.py  (53 L)
comfy_supervisor.py  (147 L)
crawl4ai_search.py  (615 L)
create_clean_rgba_master.py  (22 L)
create_pristine_metis_texture.py  (30 L)
crop_clean_master.py  (17 L)
debug_bake_tex.py  (13 L)
depth_sculpt_enhancer.py  (106 L)
dilate_skin_to_hairline.py  (25 L)
direct_texture_projector.py  (104 L)
document_extract.py  (160 L)
domain_router.py  (293 L)
dreamgaussian_run.py  (277 L)
emissive_synth.py  (271 L)
enhance_head_texture.py  (53 L)
enhance_metis_skin_texture.py  (39 L)
ent_native_browser.py  (397 L)
ephemeral_tool_sandbox.py  (168 L)
face_refine.py  (1125 L)
face_restore.py  (959 L)
faithful_scene_prompt.py  (641 L)
find_face_island.py  (51 L)
find_skin_uv.py  (16 L)
fix_hair_color_and_render.py  (30 L)
fix_hair_zenith_texture.py  (52 L)
fix_hair_zenith_uvs.py  (37 L)
fix_leg_uv_symmetry.py  (49 L)
flood_fill_clean_matte.py  (27 L)
fluid_mesh_builder.py  (339 L)
fluid_sim_baker.py  (407 L)
flux_pose_control.py  (134 L)
flux_reference_synth.py  (1202 L)
forge_layers.py  (383 L)
forge_warmup.py  (119 L)
forge_write_rig.py  (36 L)
fusion_acteurs.py  (79 L)
generate_15_masterpiece_assets.py  (123 L)
generate_all_15_glb_models.py  (153 L)
generate_art_master.py  (185 L)
generate_avatar.py  (541 L)
generate_clean_solid_tshirt.py  (248 L)
generate_consistent_multiview_references.py  (125 L)
generate_dragon_concept.py  (49 L)
generate_face_glb.py  (237 L)
generate_female_tshirt_graphic.py  (82 L)
generate_five_finger_hand.py  (80 L)
generate_mega_streetwear_tshirt.py  (248 L)
generate_natural_tshirt_graphics.py  (61 L)
generate_perfect_isolated_masterpiece.py  (281 L)
generate_perso_master_3d.py  (191 L)
generate_pro_tshirt.py  (224 L)
generate_single_clean_masterpiece.py  (240 L)
generate_tshirt_patches.py  (44 L)
glb_animation_injector.py  (789 L)
glb_clips_merge.py  (180 L)
glb_elaguer.py  (71 L)
glb_io.py  (79 L)
glb_material_writer.py  (407 L)
harmonize_metis_complexion.py  (53 L)
head_material_pbr.py  (161 L)
houdini_sim.py  (436 L)
human_prompt_director.py  (359 L)
hymotion_generate.py  (167 L)
hymotion_to_bvh.py  (128 L)
image_module_engine.py  (584 L)
image_to_motion.py  (423 L)
inspect_arm_uv.py  (29 L)
inspect_baked_tf.py  (58 L)
inspect_base_mesh.py  (16 L)
inspect_ear_texture.py  (40 L)
inspect_ear_uvs.py  (23 L)
inspect_ears_and_hair.py  (29 L)
inspect_face_island_uv.py  (27 L)
inspect_face_skin.py  (41 L)
inspect_face_uv_pixels.py  (29 L)
inspect_forearm_cross_section.py  (24 L)
inspect_forehead_polys.py  (17 L)
inspect_hands.py  (20 L)
inspect_head_bounds.py  (29 L)
inspect_head_features.py  (25 L)
inspect_orig_texture.py  (23 L)
inspect_perso_soude_source.py  (16 L)
inspect_pristine_glb.py  (9 L)
inspect_pristine_meshes.py  (13 L)
inspect_raw_tex_islands.py  (40 L)
inspect_ref_dim.py  (29 L)
inspect_saine_glb.py  (9 L)
inspect_saine_tex.py  (12 L)
inspect_skin_palette.py  (11 L)
inspect_sleeve_cuff.py  (18 L)
inspect_sleeve_mesh.py  (28 L)
inspect_texture_atlas.py  (36 L)
inspect_texture_colors.py  (14 L)
inspect_top_head.py  (37 L)
inspect_uv_face.py  (29 L)
inspect_wrist_joint.py  (29 L)
inspect_zenith_verts.py  (33 L)
install_bl_compat.py  (58 L)
kinematics_catalog.json  (920 L)
liquide_interieur.py  (219 L)
livraison_organisee.py  (361 L)
llm_disponible.py  (98 L)
make_preview_glb.py  (33 L)
material_intel_classifier.py  (563 L)
material_manifest.py  (257 L)
material_vision_pass.py  (480 L)
mesh_acceptance_gate.py  (855 L)
mesh_batch_rescue.py  (166 L)
mesh_color_diagnostic.py  (251 L)
mesh_compare.py  (116 L)
mesh_part_split.py  (375 L)
mesh_postprocess.py  (838 L)
mesh_quality_score.py  (537 L)
mesh_reshape.py  (180 L)
mesh_run_index.py  (228 L)
mesh_sanitize.py  (536 L)
mesh_screenshot.py  (575 L)
mesh_sharpen.py  (173 L)
mesh_taubin.py  (127 L)
mesh_visual_audit.py  (243 L)
mesh_weld.py  (178 L)
meshroom_run.py  (211 L)
meshy_client.py  (420 L)
mia_mocap_retarget.py  (417 L)
mia_walk_apply.py  (159 L)
mocap_bake_bpy.py  (787 L)
mocap_pipeline.py  (214 L)
model_prepare.py  (225 L)
module_progress_tracker.py  (224 L)
momask_generate.py  (236 L)
morphology.py  (318 L)
motion_autocorrect.py  (237 L)
motion_baker.py  (1574 L)
motion_clay_render.py  (229 L)
motion_composite.py  (68 L)
motion_composite_blender.py  (86 L)
motion_intent_baker.py  (360 L)
motion_intent_bpy_runner.py  (3845 L)
motion_intent_classifier.py  (668 L)
motion_parser.py  (620 L)
motion_score.py  (216 L)
motion_spec.py  (83 L)
motion_timeline_planner.py  (148 L)
motion_trend_resolver.py  (407 L)
mvadapter_i2mv_offload.py  (169 L)
mvadapter_multiview.py  (228 L)
mvadapter_retexture.py  (296 L)
native_texture_precision.py  (334 L)
natural_pixar_skin_grading.py  (46 L)
neural_process.py  (28 L)
openpose_skeleton.py  (167 L)
optimize_textured_mesh.py  (243 L)
organize_image_by_category_and_subject.py  (79 L)
organize_image_by_subject.py  (380 L)
orient_canonique.py  (105 L)
orient_rendu_bpy.py  (90 L)
overhaul_all_character_textures.py  (136 L)
paint_pbr_v21.py  (324 L)
perfect_ears_and_skin_4k.py  (29 L)
perfect_masterpiece_perso.py  (377 L)
perfect_metis_arms_and_tone.py  (219 L)
perfect_metis_skin_and_hairline.py  (40 L)
perfection_gate.py  (710 L)
photo_rectifier.py  (414 L)
porte_anti_masque.py  (99 L)
portrait_sculpt_and_texture.py  (329 L)
portrait_texture_4k.py  (328 L)
pose_analyse.py  (100 L)
postprocess_watertight_clean.py  (156 L)
poussiere_capillaire.py  (79 L)
proc_3d_printer.py  (270 L)
proc_african_savanna_elephants.py  (1097 L)
proc_african_savanna_safari_acacia.py  (1094 L)
proc_alchemist_lab.py  (591 L)
proc_alien_planet_purple.py  (457 L)
proc_alpine_meadow_bees.py  (705 L)
proc_amazon_jungle_tribe_river.py  (978 L)
proc_amsterdam_canals_dutch_houses.py  (921 L)
proc_ancient_greek_olympics.py  (880 L)
proc_ancient_library_scholar.py  (561 L)
proc_antarctic_penguins_emperor_colony.py  (596 L)
proc_aquarium.py  (379 L)
proc_arcade_machine.py  (236 L)
proc_arctic_inuit_village.py  (811 L)
proc_argentina_tango_buenos_aires.py  (744 L)
proc_argentinian_tango_milonga.py  (916 L)
proc_art_museum_gallery.py  (470 L)
proc_astronaut.py  (318 L)
proc_atlantis_submerged_temple.py  (918 L)
proc_aurora_borealis.py  (314 L)
proc_australian_outback_aboriginal_uluru.py  (954 L)
proc_australian_outback_uluru.py  (1080 L)
proc_auto_landscape.py  (129 L)
proc_autumn_forest_falling_leaves.py  (751 L)
proc_aztec_chinampa_xochimilco.py  (1182 L)
proc_basketball_hoop.py  (352 L)
proc_bavarian_oktoberfest_beerhall.py  (991 L)
proc_bbq_grill.py  (349 L)
proc_beach_umbrella.py  (277 L)
proc_belgian_bruges_canals_chocolate.py  (638 L)
proc_bhutan_tigers_nest_cliff_monastery.py  (634 L)
proc_bicycle.py  (316 L)
proc_bike_rack.py  (392 L)
proc_billiard_table.py  (401 L)
proc_bioluminescent_abyss.py  (769 L)
proc_black_hole.py  (293 L)
proc_bonsai.py  (256 L)
proc_botswana_okavango_delta_safari.py  (788 L)
proc_bowling_lane.py  (290 L)
proc_brazilian_carnival_rio.py  (993 L)
proc_butterfly_garden.py  (532 L)
proc_cable_chain.py  (193 L)
proc_cambodian_angkor_wat_temple.py  (658 L)
proc_campfire_scene.py  (329 L)
proc_camping_tent.py  (295 L)
proc_canadian_wilderness_aurora_lake.py  (752 L)
proc_capetown_table_mountain_penguins.py  (633 L)
proc_car_lowpoly.py  (226 L)
proc_cargo_ship.py  (286 L)
proc_caribbean_jamaica_reggae_beach.py  (639 L)
proc_caribbean_pirate_island_treasure.py  (1093 L)
proc_carnival_rio_samba_brazil.py  (966 L)
proc_carousel.py  (342 L)
proc_castle.py  (287 L)
proc_cathedral_gothic_interior.py  (445 L)
proc_celtic_stonehenge_druids.py  (923 L)
proc_chandelier.py  (308 L)
proc_chess_board.py  (257 L)
proc_chess_set_board.py  (528 L)
proc_chinese_dragon_new_year.py  (947 L)
proc_chinese_great_wall_dragon.py  (977 L)
proc_christmas_market_european_lights.py  (1249 L)
proc_christmas_tree.py  (325 L)
proc_circus_tent.py  (550 L)
proc_classical_violin.py  (518 L)
proc_clock_interior_mechanism.py  (381 L)
proc_clockwork_city_steampunk.py  (468 L)
proc_comet.py  (307 L)
proc_coral_reef.py  (509 L)
proc_crystal_ball.py  (237 L)
proc_crystal_cave_geode.py  (467 L)
proc_crystal_cluster.py  (219 L)
proc_cuban_havana_salsa_classic_cars.py  (843 L)
proc_cyberpunk_city.py  (459 L)
proc_desert_oasis.py  (512 L)
proc_dinosaur_trex.py  (520 L)
proc_disco_ball.py  (206 L)
proc_dna_helix.py  (285 L)
proc_domino_chain.py  (225 L)
proc_dragon_city_battle.py  (588 L)
proc_dragon_egg_lava.py  (520 L)
proc_dragon_flying.py  (484 L)
proc_dragon_lair.py  (445 L)
proc_dragon_skull_desert.py  (526 L)
proc_drone_quad.py  (270 L)
proc_drum_kit.py  (303 L)
proc_dslr_camera.py  (340 L)
proc_dubai_burj_khalifa_desert.py  (861 L)
proc_dutch_tulip_windmill_field.py  (941 L)
proc_easel.py  (366 L)
proc_egyptian_pharaoh_tomb_pyramid.py  (859 L)
proc_egyptian_pyramid_afterlife_anubis.py  (1149 L)
proc_egyptian_temple_pharaoh.py  (497 L)
proc_espresso_machine.py  (449 L)
proc_estonian_tallinn_medieval_old_town.py  (609 L)
proc_ethiopian_lalibela_rock_churches.py  (599 L)
proc_excavator_tractopelle.py  (491 L)
proc_fantasy_market.py  (608 L)
proc_ferris_wheel.py  (310 L)
proc_fighter_jet_f35.py  (480 L)
proc_fire_hydrant.py  (362 L)
proc_fire_pit.py  (327 L)
proc_flacon_parfum_lapin.py  (313 L)
proc_floating_islands_dragons.py  (493 L)
proc_floating_market_thai.py  (536 L)
proc_food_truck.py  (519 L)
proc_fountain.py  (203 L)
proc_galapagos_islands_wildlife_diversity.py  (718 L)
proc_galaxy_spiral.py  (292 L)
proc_gear_train.py  (216 L)
proc_giant_robot_mecha_battle.py  (709 L)
proc_giant_spider_cave.py  (499 L)
proc_giant_squid_battle.py  (578 L)
proc_giant_tree_of_life.py  (546 L)
proc_globe.py  (247 L)
proc_golf_cart.py  (332 L)
proc_gramophone.py  (247 L)
proc_grand_piano.py  (302 L)
proc_grandfather_clock_workshop.py  (644 L)
proc_greek_acropolis_athens_temple.py  (1006 L)
proc_greek_olympus_pantheon.py  (932 L)
proc_hammock.py  (290 L)
proc_haunted_house.py  (531 L)
proc_hawaiian_luau_volcano_hula.py  (674 L)
proc_helicopter.py  (300 L)
proc_helicopter_apache.py  (472 L)
proc_historical_person_performer.py  (798 L)
proc_hongkong_night_skyline_skyscrapers.py  (630 L)
proc_hot_air_balloon.py  (265 L)
proc_hourglass.py  (247 L)
proc_ice_cave_aurora.py  (453 L)
proc_iceberg.py  (393 L)
proc_iceland_geysir_aurora_volcanoes.py  (614 L)
proc_iguazu_falls_rainforest_toucans.py  (632 L)
proc_inca_temple_jungle.py  (936 L)
proc_indian_diwali_festival_lights.py  (1010 L)
proc_indian_holi_festival_colors.py  (996 L)
proc_indonesian_bali_temple_kecak.py  (621 L)
proc_irish_pub_dance_celtic.py  (1177 L)
proc_jamaican_blue_mountains_coffee_plantation.py  (621 L)
proc_japanese_garden.py  (440 L)
proc_japanese_hanami_sakura.py  (785 L)
proc_japanese_kyoto_torii_zen.py  (718 L)
proc_japanese_onsen_hot_springs.py  (838 L)
proc_jellyfish_bioluminescent.py  (448 L)
proc_jet_ski.py  (297 L)
proc_jungle_sloth_canopy.py  (528 L)
proc_kayak.py  (281 L)
proc_knight_tournament.py  (459 L)
proc_korean_gyeongbokgung_palace.py  (1067 L)
proc_korean_jeju_haenyeo_volcanic.py  (517 L)
proc_korean_palace_gyeongbokgung_hanbok.py  (914 L)
proc_kraken_storm_galleon.py  (908 L)
proc_laptop.py  (346 L)
proc_lava_lamp.py  (208 L)
proc_lighthouse.py  (247 L)
proc_lighthouse_storm.py  (459 L)
proc_maasai_savanna_kilimanjaro.py  (1095 L)
proc_machu_picchu_inca_andes.py  (820 L)
proc_madagascar_baobab_avenue_lemurs.py  (681 L)
proc_mailbox.py  (310 L)
proc_maldives_overwater_bungalows_reef.py  (612 L)
proc_maori_new_zealand_haka_warriors.py  (620 L)
proc_mars_rover.py  (313 L)
proc_mayan_temple_jungle.py  (755 L)
proc_mech_battle_arena.py  (585 L)
proc_medieval_feast_tavern.py  (500 L)
proc_medieval_king_coronation.py  (1304 L)
proc_meteor_impact_crater_dinosaurs.py  (870 L)
proc_mexican_dia_de_muertos.py  (1006 L)
proc_microscope.py  (252 L)
proc_microwave.py  (342 L)
proc_minecart_underground_gold_mine.py  (833 L)
proc_mongol_horde_steppe.py  (1083 L)
proc_mongolian_steppe_nomads_eagles.py  (664 L)
proc_moon_lander.py  (344 L)
proc_moroccan_marrakech_souk_medina.py  (941 L)
proc_moroccan_medina_souk.py  (813 L)
proc_motorcycle_chopper.py  (513 L)
proc_mushroom_forest.py  (433 L)
proc_nebula_space_colony.py  (490 L)
proc_neon_arcade.py  (533 L)
proc_nepalese_kathmandu_durbar_square.py  (725 L)
proc_new_orleans_jazz_mardi_gras.py  (815 L)
proc_newtons_cradle.py  (256 L)
proc_norse_yggdrasil_world_tree.py  (871 L)
proc_norwegian_fjord_viking_ship.py  (819 L)
proc_norwegian_fjord_viking_village.py  (1011 L)
proc_observatory.py  (481 L)
proc_octopus_giant.py  (401 L)
proc_origami_paper_workshop.py  (504 L)
proc_ouzbekistan_samarkand_silk_road.py  (621 L)
proc_owl_forest_night.py  (395 L)
proc_paraglider.py  (311 L)
proc_park_bench.py  (313 L)
proc_patagonia_torres_del_paine_glaciers.py  (648 L)
proc_pendulum_clock.py  (301 L)
proc_persian_palace_1001_nights.py  (1025 L)
proc_petra_jordan_treasury_canyon.py  (673 L)
proc_philippine_banaue_rice_terraces.py  (585 L)
proc_phoenix_mythical.py  (460 L)
proc_phoenix_nest_rebirth.py  (542 L)
proc_phone_booth.py  (426 L)
proc_picnic_table.py  (305 L)
proc_pinball_machine.py  (345 L)
proc_pirate_ship.py  (537 L)
proc_pirate_treasure_island.py  (1051 L)
proc_piston_crank.py  (211 L)
proc_pizza_oven.py  (411 L)
proc_planetarium_observatory_dome.py  (891 L)
proc_playground_slide.py  (312 L)
proc_playground_swing.py  (251 L)
proc_postbox.py  (373 L)
proc_provence_lavender_fields.py  (811 L)
proc_pulley_belt.py  (334 L)
proc_pyramid_egypt.py  (399 L)
proc_rainforest_thunderstorm.py  (733 L)
proc_refrigerator.py  (398 L)
proc_ringed_planet.py  (284 L)
proc_robot_arm.py  (211 L)
proc_robot_humanoid.py  (455 L)
proc_rocket_launchpad.py  (231 L)
proc_roman_colosseum_gladiators.py  (1035 L)
proc_russian_kremlin_red_square.py  (985 L)
proc_sahara_sandstorm_caravan.py  (659 L)
proc_sailboat.py  (277 L)
proc_samurai_duel_sakura.py  (762 L)
proc_sandbox.py  (321 L)
proc_satellite.py  (259 L)
proc_savanna_safari.py  (533 L)
proc_scottish_highland_castle.py  (1107 L)
proc_scottish_highland_kilts_pipers.py  (988 L)
proc_see_saw.py  (270 L)
proc_skate_ramp.py  (386 L)
proc_snow_globe.py  (280 L)
proc_soccer_goal.py  (346 L)
proc_solar_system.py  (292 L)
proc_space_station.py  (474 L)
proc_spaceship_starship.py  (462 L)
proc_spanish_andalusian_flamenco_patio.py  (998 L)
proc_spanish_flamenco_seville.py  (846 L)
proc_sports_car_smooth.py  (499 L)
proc_spring.py  (175 L)
proc_steam_locomotive.py  (313 L)
proc_steampunk_airship.py  (457 L)
proc_steampunk_armada_balloons.py  (513 L)
proc_steampunk_clock_tower.py  (500 L)
proc_steampunk_railway_station.py  (957 L)
proc_steampunk_submarine_interior.py  (523 L)
proc_street_lamp.py  (315 L)
proc_studio_microphone.py  (392 L)
proc_supernova.py  (258 L)
proc_surfboard.py  (289 L)
proc_sushi_platter.py  (229 L)
proc_swiss_alps_chalet_yodeling.py  (990 L)
proc_swiss_chalet_alps.py  (487 L)
proc_sword.py  (255 L)
proc_tahitian_polynesian_luau.py  (1120 L)
proc_tank_military_smooth.py  (455 L)
proc_telescope.py  (265 L)
proc_tennis_court.py  (289 L)
proc_texas_cowboys_rodeo_corral.py  (789 L)
proc_thai_floating_market_lanterns.py  (789 L)
proc_tibetan_monastery_himalaya.py  (877 L)
proc_titanic_ocean_liner.py  (443 L)
proc_toaster.py  (386 L)
proc_tornado.py  (408 L)
proc_tower_crane.py  (296 L)
proc_traffic_light.py  (286 L)
proc_train_station.py  (568 L)
proc_treadmill.py  (352 L)
proc_tree.py  (279 L)
proc_treehouse_village.py  (486 L)
proc_turkish_cappadocia_hot_air_balloons.py  (603 L)
proc_typewriter.py  (348 L)
proc_ufo.py  (307 L)
proc_underwater_atlantis_ruins.py  (582 L)
proc_underwater_submarine.py  (465 L)
proc_vending_machine.py  (379 L)
proc_venetian_carnival_gondola_masks.py  (997 L)
proc_vietnamese_halong_bay_junks.py  (646 L)
proc_viking_longhouse_feast.py  (1015 L)
proc_vintage_camera_studio.py  (518 L)
proc_volcanic_eruption_lava.py  (526 L)
proc_volcano.py  (297 L)
proc_washing_machine.py  (361 L)
proc_water_wheel.py  (223 L)
proc_waterfall.py  (412 L)
proc_welsh_snowdonia_castle_dragons.py  (728 L)
proc_whale_breaching_ocean.py  (518 L)
proc_windmill.py  (233 L)
proc_winter_village.py  (600 L)
proc_wishing_well.py  (243 L)
proc_witch_cottage_forest.py  (608 L)
proc_witch_potion_brewing.py  (1038 L)
proc_workbench_scene.py  (344 L)
proc_wormhole.py  (278 L)
proc_xylophone.py  (285 L)
proc_yacht_luxury.py  (560 L)
proc_yellowstone_geysers_bison_wolves.py  (635 L)
project_photo_4k.py  (234 L)
ranger_generations.py  (55 L)
reconstruct_flawless_perso.py  (277 L)
reference_visual_search.py  (409 L)
render_360_turntable.py  (56 L)
render_double_turntable.py  (51 L)
render_dual_portrait.py  (114 L)
render_female_avatar_master.py  (117 L)
render_female_master_verification.py  (121 L)
render_hand_verification.py  (79 L)
render_hand_zoom.py  (63 L)
render_iso_turntable.py  (52 L)
render_master_verification.py  (97 L)
render_portrait_hd.py  (90 L)
render_project_turntable.py  (48 L)
render_saine_check.py  (42 L)
render_saine_preview.py  (33 L)
render_studio_verre.py  (56 L)
render_transparent_vector_tshirt.py  (209 L)
render_vector_tshirt.py  (216 L)
render_views.py  (82 L)
render_vizion_preview.py  (33 L)
restore_crisp_features_4k.py  (29 L)
reuv_rebake.py  (214 L)
rigify_autorig.py  (1759 L)
roughness_realism.py  (138 L)
roughness_synth.py  (286 L)
run_deep_image_benchmark.py  (167 L)
run_masterpiece_pack_generator.py  (67 L)
run_monobloc_world.py  (120 L)
run_mvadapter_benchmark.py  (48 L)
run_mvadapter_benchmark_cpu.py  (45 L)
run_real_pipeline_optimizer.py  (111 L)
run_sota_guild_hall_master.sh  (132 L)
run_sota_production_pipeline.py  (176 L)
run_trellis_sota_guild_hall.py  (147 L)
run_true_360_masterpiece_pipeline.py  (282 L)
run_ultimate_benchmark_dragon.py  (236 L)
run_ultra_complex_suite.py  (78 L)
runtime_prepare.py  (200 L)
sample_reference_colors.py  (29 L)
scene_compose_bpy.py  (834 L)
scene_composer.py  (222 L)
scene_intelligence.py  (228 L)
scene_orchestrator.py  (1077 L)
score_history.py  (298 L)
sculpted_water_animator.py  (270 L)
segment_materiaux_zones.py  (255 L)
selection_sujet.py  (175 L)
sim_vers_glb.py  (177 L)
smoke_card_builder.py  (357 L)
smooth_forehead_ridge.py  (29 L)
soft_drape_baker.py  (153 L)
split_multiview_strip.py  (25 L)
stage_quality_gate.py  (94 L)
studio_voix.py  (1030 L)
subject_kind_extractor.py  (215 L)
texture_despeckle.py  (76 L)
texture_despeckle_atlas.py  (706 L)
texture_fidelity.py  (266 L)
texture_fidelity_bpy.py  (410 L)
texture_hands_caramel.py  (35 L)
three_d_blender_heavy_test.py  (1124 L)
three_d_regression_suite.py  (800 L)
tool_inspector.py  (132 L)
tracker_helper.py  (119 L)
unify_metis_skin_and_pose.py  (190 L)
upright_object.py  (332 L)
uv_unwrap_propre.py  (122 L)
verify_mesh_deformation.py  (61 L)
vlm_judge.py  (127 L)
voice_service.py  (1114 L)
web_action_browser.py  (85 L)
zone_mask_baker.py  (182 L)
```

</details>

<details><summary>AuroraIA/application/python-services/_hy3dpaint — 3 fichiers</summary>

```text
convert_utils.py  (140 L)
demo.py  (35 L)
textureGenPipeline.py  (194 L)
```

</details>

<details><summary>AuroraIA/application/python-services/_hy3dpaint/DifferentiableRenderer — 8 fichiers</summary>

```text
MeshRender.py  (1418 L)
__init__.py  (0 L)
camera_utils.py  (107 L)
compile_fixed.bat  (62 L)
compile_mesh_painter.sh  (1 L)
mesh_utils.py  (287 L)
setup.py  (55 L)
test_module.py  (59 L)
```

</details>

<details><summary>AuroraIA/application/python-services/_hy3dpaint/custom_rasterizer — 1 fichiers</summary>

```text
setup.py  (50 L)
```

</details>

<details><summary>AuroraIA/application/python-services/_hy3dpaint/custom_rasterizer/custom_rasterizer — 2 fichiers</summary>

```text
__init__.py  (4 L)
render.py  (32 L)
```

</details>

<details><summary>AuroraIA/application/python-services/_hy3dpaint/custom_rasterizer/lib/custom_rasterizer_kernel — 1 fichiers</summary>

```text
__init__.py  (0 L)
```

</details>

<details><summary>AuroraIA/application/python-services/_hy3dpaint/hunyuanpaintpbr — 2 fichiers</summary>

```text
__init__.py  (39 L)
pipeline.py  (736 L)
```

</details>

<details><summary>AuroraIA/application/python-services/_hy3dpaint/hunyuanpaintpbr/unet — 3 fichiers</summary>

```text
attn_processor.py  (839 L)
model.py  (622 L)
modules.py  (1102 L)
```

</details>

<details><summary>AuroraIA/application/python-services/_hy3dpaint/src — 1 fichiers</summary>

```text
__init__.py  (13 L)
```

</details>

<details><summary>AuroraIA/application/python-services/_hy3dpaint/src/data — 2 fichiers</summary>

```text
__init__.py  (13 L)
objaverse_hunyuan.py  (79 L)
```

</details>

<details><summary>AuroraIA/application/python-services/_hy3dpaint/src/data/dataloader — 2 fichiers</summary>

```text
loader_util.py  (219 L)
objaverse_loader_forTexturePBR.py  (146 L)
```

</details>

<details><summary>AuroraIA/application/python-services/_hy3dpaint/src/utils — 2 fichiers</summary>

```text
__init__.py  (13 L)
train_util.py  (40 L)
```

</details>

<details><summary>AuroraIA/application/python-services/_hy3dpaint/utils — 7 fichiers</summary>

```text
__init__.py  (13 L)
image_super_utils.py  (50 L)
multiview_utils.py  (129 L)
pipeline_utils.py  (135 L)
simplify_mesh_utils.py  (62 L)
torchvision_fix.py  (111 L)
uvwrap_utils.py  (32 L)
```

</details>

<details><summary>AuroraIA/application/python-services/_patches — 2 fichiers</summary>

```text
custom_rasterizer_setup.py  (30 L)
mesh_render.py  (943 L)
```

</details>

<details><summary>AuroraIA/application/python-services/_patches/hy3dpaint_2.1 — 3 fichiers</summary>

```text
DifferentiableRenderer_setup.py  (55 L)
build_hy3d21.bat  (36 L)
custom_rasterizer_setup.py  (50 L)
```

</details>

<details><summary>AuroraIA/application/python-services/aurora_code — 40 fichiers</summary>

```text
aurora_code_enrich.py  (178 L)
aurora_code_loop.py  (367 L)
aurora_code_remote.py  (323 L)
aurora_code_validators.py  (360 L)
bridge_agentic_stream.py  (394 L)
cdp_client.mjs  (151 L)
cdp_drive.mjs  (303 L)
cdp_scenarios.mjs  (154 L)
code_apk_package.py  (207 L)
code_loop_cli.py  (102 L)
code_loop_files.py  (137 L)
code_loop_runtime.py  (194 L)
code_loop_state.json  (144 L)
code_loop_state.py  (17 L)
execution_android.py  (340 L)
execution_android_app.py  (123 L)
execution_android_profiles.py  (19 L)
execution_embedded.py  (319 L)
execution_lab.py  (287 L)
execution_tooling.py  (140 L)
intermodule_3d_quality.py  (288 L)
intermodule_asset_reuse.py  (110 L)
intermodule_assets.py  (352 L)
intermodule_rag.py  (192 L)
model_ab_coder.py  (113 L)
model_ab_complex.py  (118 L)
model_ab_test.py  (96 L)
model_bench_hard.py  (177 L)
playwright_execute.mjs  (95 L)
queue_pages.json  (14 L)
queue_pages_v2.json  (14 L)
queue_retry_v2_failed.json  (4 L)
test_bridge_agentic_stream.py  (63 L)
test_code_loop_files.py  (35 L)
test_intermodule_assets.py  (235 L)
test_simulation_environments.py  (94 L)
tooling_eval.py  (278 L)
ui_capture.mjs  (69 L)
ui_generate_capture.mjs  (110 L)
visual_render_audit.py  (141 L)
```

</details>

<details><summary>AuroraIA/application/python-services/aurora_hunyuan — 17 fichiers</summary>

```text
aurora_animate.py  (659 L)
aurora_architect.py  (69 L)
aurora_classify.py  (307 L)
aurora_critic.py  (258 L)
aurora_hunyuan_wrapper.py  (352 L)
aurora_loop.py  (297 L)
aurora_loop_robust.py  (193 L)
aurora_rebake.py  (154 L)
aurora_rerender.py  (138 L)
aurora_scene_builder.py  (85 L)
aurora_state.json  (392 L)
aurora_trellis_wrapper.py  (596 L)
aurora_vision_research.py  (150 L)
blender_mesh_auditor.py  (69 L)
blender_mesh_repair.py  (61 L)
pipeline_hunyuan_realistic.py  (474 L)
pipeline_hunyuan_robust.py  (229 L)
```

</details>

<details><summary>AuroraIA/application/python-services/aurora_uplift — 1 fichiers</summary>

```text
aurora_module_uplift.py  (326 L)
```

</details>

<details><summary>AuroraIA/application/python-services/cyber — 7 fichiers</summary>

```text
__init__.py  (1 L)
_safety.py  (189 L)
forensics_ops.py  (253 L)
network_ops.py  (318 L)
password_ops.py  (127 L)
stego_ops.py  (286 L)
test_safety.py  (63 L)
```

</details>

<details><summary>AuroraIA/application/python-services/reference_profiles — 4 fichiers</summary>

```text
lincoln_smithsonian_head_document.json  (1123 L)
lincoln_volk_hands_document.json  (661 L)
lincoln_volk_life_mask_document.json  (1072 L)
strimer_plus_v2.json  (78 L)
```

</details>

<details><summary>AuroraIA/application/python-services/storage — 4 fichiers</summary>

```text
__init__.py  (2 L)
aurora_storage.py  (563 L)
setup_key.py  (191 L)
test_aurora_storage.py  (156 L)
```

</details>

<details><summary>AuroraIA/application/routes — 26 fichiers</summary>

```text
asset_bp_routes.py  (179 L)
cinema_bp_routes.py  (2422 L)
cli_bp_routes.py  (1292 L)
comfy_life_bp_routes.py  (63 L)
comfy_proxy_bp_routes.py  (24 L)
connect_bp_routes.py  (317 L)
cowork_ext_bp_routes.py  (5020 L)
cowork_file_bp_routes.py  (325 L)
ext_bp_routes.py  (17 L)
fs_bp_routes.py  (104 L)
hardware_bp_routes.py  (91 L)
iot_bp_routes.py  (161 L)
ollama_enh_bp_routes.py  (63 L)
ollama_list_bp_routes.py  (21 L)
postgres_bp_routes.py  (45 L)
python_bp_routes.py  (1318 L)
python_prog_bp_routes.py  (101 L)
repo_bp_routes.py  (341 L)
s3_bp_routes.py  (68 L)
status_bp_routes.py  (28 L)
sysinfo_bp_routes.py  (51 L)
upload_bp_routes.py  (40 L)
vite_bp_routes.py  (3226 L)
voice_bp_routes.py  (956 L)
web_action_bp_routes.py  (44 L)
web_search_bp_routes.py  (770 L)
```

</details>

<details><summary>AuroraIA/application/scripts — 19 fichiers</summary>

```text
apercu_glb_three.mjs  (107 L)
conformance.mjs  (59 L)
conformanceMesures.mjs  (911 L)
conformance_mesures.py  (166 L)
expertise-artefacts.py  (413 L)
expertise-livrables.mjs  (308 L)
free-dev-port.mjs  (123 L)
garde-architecture.py  (232 L)
image_cli.mjs  (849 L)
prompts-humains.json  (110 L)
reparer-livrables.mjs  (154 L)
route_test.mjs  (57 L)
run_manual_caine.sh  (7 L)
start-cloud.mjs  (21 L)
verify-explanation.mjs  (52 L)
```

</details>

<details><summary>AuroraIA/application/scripts/code_harness — 34 fichiers</summary>

```text
_chk3.mjs  (9 L)
_chk4.mjs  (8 L)
_promptchk.mjs  (14 L)
acceptance_behaviour.mjs  (286 L)
aesthetic_capture.mjs  (221 L)
bridge_ndjson_runner.mjs  (562 L)
capability_probe.mjs  (379 L)
final_heavy_validation.sh  (134 L)
final_screenshot_pixel_audit.mjs  (90 L)
final_tsc_scope_check.mjs  (52 L)
final_visual_proof.mjs  (310 L)
gatecheck.mjs  (15 L)
gatecheck1.mjs  (15 L)
harness_env.mjs  (92 L)
hooks.mjs  (44 L)
integrity_check.mjs  (30 L)
integrity_check2.mjs  (16 L)
intent.mjs  (39 L)
loadcheck.mjs  (41 L)
loopdbg.mjs  (13 L)
orphan_scan.mjs  (274 L)
parsetest.mjs  (42 L)
project_build.mjs  (250 L)
react_key_probe.ts  (19 L)
render_audit.mjs  (487 L)
run.mjs  (200 L)
runner_single_instance.mjs  (114 L)
stack_resolve.mjs  (101 L)
verify_bridge_parity.py  (155 L)
viewer.mjs  (59 L)
viewer_publish.mjs  (291 L)
ws15_asset_export_proof.ts  (89 L)
ws7_isolation_proof.mjs  (164 L)
```

</details>

<details><summary>AuroraIA/application/src — 3 fichiers</summary>

```text
App.tsx  (1513 L)
main.tsx  (115 L)
vite-env.d.ts  (8 L)
```

</details>

<details><summary>AuroraIA/application/src-tauri — 3 fichiers</summary>

```text
Cargo.toml  (39 L)
build.rs  (3 L)
tauri.conf.json  (92 L)
```

</details>

<details><summary>AuroraIA/application/src-tauri/.cargo — 1 fichiers</summary>

```text
config.toml  (2 L)
```

</details>

<details><summary>AuroraIA/application/src-tauri/capabilities — 1 fichiers</summary>

```text
main.json  (67 L)
```

</details>

<details><summary>AuroraIA/application/src-tauri/src — 3 fichiers</summary>

```text
commands.rs  (3121 L)
lib.rs  (169 L)
main.rs  (5 L)
```

</details>

<details><summary>AuroraIA/application/src/__tests__ — 3 fichiers</summary>

```text
comfyJobMonitor.test.ts  (84 L)
drawingExplanation.test.ts  (129 L)
imageGenerationSafety.test.ts  (29 L)
```

</details>

<details><summary>AuroraIA/application/src/components — 82 fichiers</summary>

```text
AcademyFlashcards.tsx  (252 L)
AcademyMindMap.tsx  (84 L)
AcademyTable.tsx  (106 L)
AchievementsPanel.tsx  (1004 L)
ApiEmbedPanel.tsx  (144 L)
AppErrorBoundary.tsx  (116 L)
AppShell.tsx  (328 L)
AskAboutContentBox.tsx  (145 L)
AuroraAgentMascot.tsx  (356 L)
AuroraAgentScene.tsx  (493 L)
AuroraAgentSettingsPanel.tsx  (210 L)
AuroraAmbientField.tsx  (174 L)
AuroraAvatar.tsx  (1583 L)
AuroraCommandPalette.tsx  (358 L)
AuroraSphereV1.tsx  (377 L)
AuroraV1AppShell.tsx  (380 L)
AuroraV1MobileShell.tsx  (392 L)
AuroraV3MobileShell.tsx  (359 L)
AuroraV4AppShell.tsx  (286 L)
AvatarLive2D.tsx  (441 L)
AvatarSelectorModal.tsx  (136 L)
AvatarTalkingVideo.tsx  (115 L)
ClarificationDialog.tsx  (175 L)
CodeBlock.tsx  (137 L)
CodeCorrectionLog.tsx  (234 L)
CodeFileTree.tsx  (169 L)
CodeMirrorViewer.tsx  (203 L)
CodeProjectPreview.tsx  (328 L)
CommandPalette.tsx  (337 L)
ConnectionIndicator.tsx  (283 L)
ConnectorRecommendationsPanel.tsx  (176 L)
ContextFilesField.tsx  (109 L)
CoworkConfirmDialog.tsx  (136 L)
CoworkExtractionStatsTile.tsx  (332 L)
CoworkOverlay.tsx  (4442 L)
CoworkSettingsDialog.tsx  (753 L)
CyberWeeklyChallenges.tsx  (131 L)
DeckMindMap.tsx  (249 L)
EntDashboard.tsx  (534 L)
ExamBlancPanel.tsx  (319 L)
FavoriteButton.tsx  (121 L)
FloatingShell.tsx  (485 L)
GeneratedDownloads.tsx  (158 L)
GlobalSearch.tsx  (192 L)
HelpFab.tsx  (40 L)
InpaintingPanel.tsx  (231 L)
KeyboardCheatsheet.tsx  (225 L)
LeitnerReviewPanel.tsx  (118 L)
LivePreviewFrame.tsx  (94 L)
MachineConnectionsPanel.tsx  (257 L)
MarkdownPro.tsx  (185 L)
MissionControlRail.tsx  (280 L)
MobileGrimoire.tsx  (1202 L)
ModuleAssetPackCard.tsx  (120 L)
ModuleErrorBoundary.tsx  (101 L)
PomodoroTimer.tsx  (145 L)
PrivilegeBootstrapDialog.tsx  (113 L)
ProgressStats.tsx  (98 L)
PromptLibraryPanel.tsx  (194 L)
RecoveryBanner.tsx  (94 L)
ReferenceInspectorPanel.tsx  (223 L)
RigEditor.tsx  (118 L)
RigPlayer.tsx  (272 L)
SaveDialog.tsx  (173 L)
ScrollToTop.tsx  (75 L)
SessionSwitcher.tsx  (167 L)
SettingsPanel.tsx  (3201 L)
Sidebar.tsx  (117 L)
SkinSafeView.tsx  (142 L)
Sparkline.tsx  (133 L)
SpatialCanvas.tsx  (948 L)
StudioHero.tsx  (109 L)
SubjectSelectPanel.tsx  (135 L)
TextPreviewExpander.tsx  (899 L)
ThreeDProgressOverlay.tsx  (228 L)
TitleBar.tsx  (194 L)
ToastContainer.tsx  (50 L)
VoiceLiveChat.tsx  (143 L)
VoicePushToTalk.tsx  (108 L)
VoiceQuickToggle.tsx  (158 L)
WeeklyChallenges.tsx  (162 L)
codeProjectPreviewHtml.ts  (122 L)
```

</details>

<details><summary>AuroraIA/application/src/components/chat — 3 fichiers</summary>

```text
InlineModelViewer.tsx  (230 L)
MediaEmbed.tsx  (504 L)
SourcesPanel.tsx  (239 L)
```

</details>

<details><summary>AuroraIA/application/src/components/generationFx — 6 fichiers</summary>

```text
GenerationFxHost.tsx  (885 L)
comfyProgress.ts  (32 L)
fxBus.ts  (120 L)
mascots.tsx  (422 L)
scenes.ts  (1256 L)
voiceCharacter.tsx  (278 L)
```

</details>

<details><summary>AuroraIA/application/src/components/learning — 2 fichiers</summary>

```text
TutorialRunner.tsx  (411 L)
TutorialsPanel.tsx  (187 L)
```

</details>

<details><summary>AuroraIA/application/src/components/learning/sim — 1 fichiers</summary>

```text
Molecule3D.tsx  (233 L)
```

</details>

<details><summary>AuroraIA/application/src/components/studio — 4 fichiers</summary>

```text
FightCloudBadge.tsx  (71 L)
Roster.tsx  (141 L)
SidebarPersona.tsx  (42 L)
avatars.tsx  (1323 L)
```

</details>

<details><summary>AuroraIA/application/src/components/voice — 5 fichiers</summary>

```text
LyraCharacter.tsx  (479 L)
MusicStudio.tsx  (357 L)
VoiceLandscape.tsx  (179 L)
VoiceReplicationStudio.tsx  (1634 L)
VoiceStage.tsx  (697 L)
```

</details>

<details><summary>AuroraIA/application/src/config — 2 fichiers</summary>

```text
models.ts  (544 L)
moduleAssetPacks.ts  (377 L)
```

</details>

<details><summary>AuroraIA/application/src/hooks — 23 fichiers</summary>

```text
useAbortableGeneration.ts  (70 L)
useAcademyViewLogic.ts  (2209 L)
useAchievementToasts.ts  (126 L)
useCameraLive.ts  (407 L)
useChatViewLogic.ts  (438 L)
useCodeViewLogic.ts  (192 L)
useCoworkLiveCounters.ts  (89 L)
useCyberViewLogic.ts  (1216 L)
useDrawingViewLogic.ts  (792 L)
useFileDrop.ts  (84 L)
useGenerationRecovery.ts  (182 L)
useImageViewLogic.ts  (1046 L)
useIsMobile.ts  (31 L)
useLinuxRuntimeFirstRun.ts  (33 L)
useManagedRuntime.ts  (335 L)
useModelViewLogic.ts  (130 L)
useModuleAssetPack.ts  (473 L)
useModuleStreak.ts  (34 L)
useRealAgents.ts  (47 L)
useRuntimeTelemetry.ts  (85 L)
useStudioDiagnostics.ts  (214 L)
useTauri.ts  (1868 L)
useVoiceLive.ts  (855 L)
```

</details>

<details><summary>AuroraIA/application/src/services — 347 fichiers</summary>

```text
academicContentVerification.ts  (201 L)
achievements.ts  (969 L)
auroraAgents.ts  (484 L)
auroraExpertPrompts.ts  (330 L)
auroraExtensionBridge.ts  (498 L)
auroraOutputPaths.ts  (133 L)
auroraVoice.ts  (570 L)
bacResources.ts  (133 L)
blenderBridge.ts  (297 L)
characterForge.ts  (601 L)
codeAcceptanceCriteria.ts  (203 L)
codeAccessibilityGate.ts  (178 L)
codeAgenticGenerationPhase.ts  (176 L)
codeApostropheRepair.ts  (105 L)
codeArchitecturePlan.ts  (348 L)
codeArchitecturePlanContract.ts  (71 L)
codeArchitecturePlanEntryContract.ts  (134 L)
codeArchitecturePlanFallback.ts  (178 L)
codeArchitecturePlanInstructions.ts  (66 L)
codeArchitecturePlanSelection.ts  (85 L)
codeArrayContainerAccess.ts  (126 L)
codeArtifactRedaction.ts  (98 L)
codeAutoCorrection.ts  (398 L)
codeBestDeliverySelection.ts  (149 L)
codeBinaryAssetPaths.ts  (69 L)
codeBriefPalette.ts  (176 L)
codeBrowserWorkspaceRuntime.ts  (381 L)
codeCodegenDependencies.ts  (214 L)
codeColorMetrics.ts  (126 L)
codeCommandStderr.ts  (104 L)
codeCompositionAttribution.ts  (100 L)
codeCompositionGate.ts  (343 L)
codeCorrectionBudget.ts  (44 L)
codeCorrectionContextGathering.ts  (119 L)
codeCorrectionCycle.ts  (124 L)
codeCorrectionErrorPatterns.ts  (94 L)
codeCorrectionInstructions.ts  (76 L)
codeCorrectionLog.ts  (38 L)
codeCorrectionMessages.ts  (191 L)
codeCorrectionPromptBudget.ts  (119 L)
codeCorrectionQualityGates.ts  (143 L)
codeCorrectionRegressionFeedback.ts  (113 L)
codeDanglingBinaryAssets.ts  (139 L)
codeDesignDirectiveBlocks.ts  (316 L)
codeDesignDirectiveLibraries.ts  (19 L)
codeDesignDirectives.ts  (224 L)
codeDesignMarketingArchetypes.ts  (231 L)
codeDesignPolishGate.ts  (107 L)
codeDesignReference.ts  (117 L)
codeDesignReferenceHtml.ts  (398 L)
codeDesignReferenceSubjects.ts  (331 L)
codeDesignReferenceThree.ts  (153 L)
codeDesignResearch.ts  (169 L)
codeDesignResearchCatalog.ts  (302 L)
codeDesignSpec.ts  (244 L)
codeDesignSpecializedBlocks.ts  (47 L)
codeDesignTokenGate.ts  (189 L)
codeDevServer.ts  (300 L)
codeDevServerCommand.ts  (129 L)
codeEscapedNewlines.ts  (59 L)
codeExecutorQualityContract.ts  (262 L)
codeFidelityGate.ts  (229 L)
codeFileExtensionCoherence.ts  (210 L)
codeFileStateCapture.ts  (30 L)
codeFileTreeModel.ts  (193 L)
codeFollowUpAnalysis.ts  (308 L)
codeFollowUpPreparation.ts  (82 L)
codeFormattingArtifacts.ts  (177 L)
codeGeneratedDependencyPolicy.ts  (37 L)
codeGeneratedFileParser.ts  (316 L)
codeGeneratedFileSanitizer.ts  (317 L)
codeGeneratedTypeScriptRepair.ts  (65 L)
codeGenerationActionProducer.ts  (308 L)
codeGenerationActionProtocol.ts  (225 L)
codeGenerationActionSalvage.ts  (180 L)
codeGenerationCommandRunner.ts  (127 L)
codeGenerationDiagnostics.ts  (70 L)
codeGenerationExecutor.ts  (239 L)
codeGenerationOutputRetry.ts  (339 L)
codeGenerationQueue.ts  (214 L)
codeGenerationTools.ts  (129 L)
codeHtmlAssetRepair.ts  (36 L)
codeImportExportShape.ts  (380 L)
codeIncrementalPatchScope.ts  (81 L)
codeInfrastructureFailure.ts  (228 L)
codeInitialAgenticGeneration.ts  (94 L)
codeIntent.ts  (21 L)
codeIntentArchitecturePrompt.ts  (56 L)
codeIntentAssetTokens.ts  (123 L)
codeIntentAssets.ts  (68 L)
codeIntentBrandProfiles.ts  (20 L)
codeIntentBrandProfilesA.ts  (369 L)
codeIntentBrandProfilesB.ts  (382 L)
codeIntentClassification.ts  (399 L)
codeIntentCommands.ts  (164 L)
codeIntentComplexity.ts  (56 L)
codeIntentFileCount.ts  (63 L)
codeIntentFinalization.ts  (135 L)
codeIntentFollowup.ts  (82 L)
codeIntentGameCatalog.ts  (260 L)
codeIntentIncrementReuse.ts  (61 L)
codeIntentLanguage.ts  (33 L)
codeIntentPlatformHeuristics.ts  (65 L)
codeIntentSemanticSignals.ts  (90 L)
codeIntentSignalUtils.ts  (30 L)
codeIntentSignals.ts  (218 L)
codeIntentSubject.ts  (111 L)
codeIntentTypes.ts  (213 L)
codeInterModuleAssetIntegration.ts  (146 L)
codeInterModuleAssets.ts  (368 L)
codeInteractive3DGate.ts  (71 L)
codeInterruptedDelivery.ts  (85 L)
codeLLMRefusal.ts  (67 L)
codeLauncherPromptContract.ts  (50 L)
codeLexicalAnalysis.ts  (211 L)
codeLivePreviewPolicy.ts  (15 L)
codeManifestVersion.ts  (41 L)
codeMissingModuleCompletion.ts  (248 L)
codeMissingRouterProvider.ts  (142 L)
codeMissingTypeImport.ts  (162 L)
codeMissionControl.ts  (323 L)
codeMissionReview.ts  (376 L)
codeMissionShared.ts  (124 L)
codeModelResidency.ts  (80 L)
codeModelRouting.ts  (230 L)
codeMultiPassCritique.ts  (113 L)
codeNpmDiagnostics.ts  (128 L)
codeOrchestrator.ts  (371 L)
codeOrchestratorReexports.ts  (29 L)
codeOrchestratorTypes.ts  (71 L)
codeOutputFiles.ts  (333 L)
codeOutputImageRepair.ts  (111 L)
codeOutputIntelligent.ts  (325 L)
codePatchMatching.ts  (114 L)
codePerformanceGate.ts  (161 L)
codePipelineFinalization.ts  (130 L)
codePipelinePhases.ts  (260 L)
codePipelinePreparation.ts  (164 L)
codePipelineRuntime.ts  (63 L)
codePreflight.ts  (326 L)
codePreflightProbe.ts  (199 L)
codeProjectEmission.ts  (393 L)
codeProjectGeneratorRegistry.ts  (105 L)
codeProjectImportGraph.ts  (122 L)
codeProjectMemory.ts  (217 L)
codeProjectMemoryPersistence.ts  (93 L)
codeProjectReadme.ts  (199 L)
codeProjectReadmeInventory.ts  (302 L)
codeProjectReadmeRunbook.ts  (245 L)
codeProjectScaffoldFiles.ts  (150 L)
codeProjectSupportFiles.ts  (361 L)
codeProjectTailwindSupport.ts  (151 L)
codeProjectTree.ts  (351 L)
codeProjectTypeStackContract.ts  (149 L)
codeProjectValidation.ts  (399 L)
codeProjectWriter.ts  (202 L)
codePromptHints.ts  (138 L)
codeProtocolLeakGuard.ts  (141 L)
codePythonEnvironment.ts  (9 L)
codeQualityGates.ts  (358 L)
codeReasoningEngine.ts  (191 L)
codeRegressionGuard.ts  (384 L)
codeRenderCausalOrder.ts  (109 L)
codeRenderedAestheticScore.ts  (236 L)
codeResearch.ts  (301 L)
codeRuntimeDependencies.ts  (29 L)
codeSandbox.ts  (365 L)
codeSandboxCacheVolume.ts  (95 L)
codeSandboxCommands.ts  (327 L)
codeSandboxEmptyTestSuite.ts  (91 L)
codeSandboxFiles.ts  (378 L)
codeSandboxGc.ts  (103 L)
codeSandboxGpu.ts  (137 L)
codeSandboxIsolation.ts  (394 L)
codeSandboxIsolationProbes.ts  (260 L)
codeSandboxLaunchRuntime.ts  (70 L)
codeSandboxNetworkPolicy.ts  (128 L)
codeSandboxRegistryRepair.ts  (336 L)
codeSandboxRuntime.ts  (17 L)
codeSandboxSilentStep.ts  (162 L)
codeSandboxToolchains.ts  (64 L)
codeSandboxTypes.ts  (48 L)
codeSandboxWorkspace.ts  (145 L)
codeSecretRemediation.ts  (59 L)
codeSemanticIntentClassifier.ts  (173 L)
codeSemanticIntentGuard.ts  (158 L)
codeSimulationLab.ts  (149 L)
codeStarterTemplates.ts  (392 L)
codeStaticAccessibility.ts  (66 L)
codeStaticCompleteness.ts  (111 L)
codeStaticComplexity.ts  (53 L)
codeStaticCriticShared.ts  (37 L)
codeStaticCritics.ts  (50 L)
codeStaticProjectIntegrity.ts  (304 L)
codeStaticSecurity.ts  (160 L)
codeStaticSecurityRules.ts  (284 L)
codeStaticStructure.ts  (93 L)
codeStaticSyntax.ts  (139 L)
codeStreamEvents.ts  (350 L)
codeStructuralAnalysis.ts  (274 L)
codeStructuralMetrics.ts  (161 L)
codeStyleConstraints.ts  (98 L)
codeSubjectAssets.ts  (80 L)
codeSubjectPromptContract.ts  (105 L)
codeSystemPromptContracts.ts  (398 L)
codeSystemPromptProductShapes.ts  (199 L)
codeSystemPrompts.ts  (189 L)
codeTailwindSignals.ts  (46 L)
codeTailwindToolchainContract.ts  (192 L)
codeTailwindUsage.ts  (98 L)
codeTargetedRepairPass.ts  (220 L)
codeTargetedRepairScope.ts  (230 L)
codeTestToolchainContract.ts  (171 L)
codeToolchainDiagnostics.ts  (111 L)
codeToolingLoop.ts  (254 L)
codeTransitiveClosure.ts  (243 L)
codeTransportBackoff.ts  (38 L)
codeTreeSitterAst.ts  (234 L)
codeTsConfigPolicy.ts  (42 L)
codeValidationCorrectionLoop.ts  (369 L)
codeValidationScoring.ts  (170 L)
codeViewerAssets.ts  (50 L)
codeViewerHtml.ts  (181 L)
codeViewerIndex.ts  (335 L)
codeVisualAuditClient.ts  (132 L)
codeVisualCorrectionDecision.ts  (73 L)
codeVisualFallbacks.ts  (40 L)
codeVisualFidelity.ts  (390 L)
codeVisualFidelityCritique.ts  (46 L)
codeVisualFidelityDetectors.ts  (101 L)
codeVisualFidelityProfiles.ts  (121 L)
codeVisualRenderAudit.ts  (246 L)
codeVisualSurfaces.ts  (36 L)
codeWebResearchClient.ts  (69 L)
comfyJobMonitor.ts  (102 L)
compoundScene.ts  (136 L)
conversationMemory.ts  (278 L)
conversationOrchestrator.ts  (785 L)
conversationSentiment.ts  (295 L)
conversationToneMatcher.ts  (186 L)
conversationVerification.ts  (55 L)
coworkActionSequenceAuditor.ts  (301 L)
coworkAudit.ts  (239 L)
coworkBrowserDetect.ts  (62 L)
coworkBrowserDetectPure.ts  (148 L)
coworkClarification.ts  (110 L)
coworkConnectorPill.ts  (93 L)
coworkConnectorPin.ts  (432 L)
coworkConnectors.ts  (3887 L)
coworkContentDigest.ts  (251 L)
coworkConversation.ts  (209 L)
coworkExecutor.ts  (980 L)
coworkExtractionStats.ts  (557 L)
coworkMission.ts  (296 L)
coworkOrchestrator.ts  (818 L)
coworkPipeline.ts  (250 L)
coworkPlanDependencyAnalyzer.ts  (246 L)
coworkPlanEstimator.ts  (410 L)
coworkPlanParser.ts  (1396 L)
coworkPlanRollback.ts  (166 L)
coworkPlanner.ts  (3821 L)
coworkPlannerCtxEnricher.ts  (259 L)
coworkProjectThread.ts  (696 L)
coworkSafety.ts  (585 L)
coworkSessionStore.ts  (192 L)
coworkSettings.ts  (405 L)
coworkTypes.ts  (173 L)
deckMindMap.ts  (220 L)
drawingAutoLayout.ts  (336 L)
drawingColorTools.ts  (268 L)
drawingCurveSmoothing.ts  (159 L)
drawingExplanation.ts  (166 L)
drawingStyleAndSvg.ts  (320 L)
entAdapters.ts  (259 L)
entCredentialBridge.ts  (391 L)
entDocParser.ts  (142 L)
entEvalDetector.ts  (165 L)
entHarvestService.ts  (111 L)
entNotesAnalysis.ts  (138 L)
entNotifScheduler.ts  (160 L)
entRevisionBuilder.ts  (208 L)
ephemeralToolRunner.ts  (89 L)
flashcardVerification.ts  (291 L)
generationContract.ts  (409 L)
humanPromptDirector.ts  (497 L)
humanoidAnatomy.ts  (120 L)
imageAspectRecommender.ts  (235 L)
imageCompositionRules.ts  (184 L)
imageConversationContract.ts  (195 L)
imageGenerationSafety.ts  (69 L)
imagePromptBuilder.ts  (708 L)
imagePromptDiff.ts  (176 L)
imageVariationPicker.ts  (200 L)
intentRouter.ts  (442 L)
kinematicsLibrary.ts  (1214 L)
labAssistant.ts  (180 L)
learningResearch.ts  (571 L)
learningSemanticEval.ts  (297 L)
llmTimebox.ts  (47 L)
machineConnectors.ts  (187 L)
meshPostprocess.ts  (198 L)
meshRescue.ts  (740 L)
modelJson.ts  (73 L)
moduleConnectorRecommendations.ts  (625 L)
moduleCoordinator.ts  (54 L)
moduleFileExchange.ts  (160 L)
modulePipelineStages.ts  (516 L)
moduleProgressTracker.ts  (292 L)
motionPipeline.ts  (187 L)
motionSerializer.ts  (122 L)
musicStudio.ts  (108 L)
ollamaFirstByteWatchdog.ts  (154 L)
ollamaResilience.ts  (928 L)
ollamaStream.ts  (46 L)
oralModeClassifier.ts  (357 L)
pbrProfile.ts  (157 L)
pythonJobClient.ts  (220 L)
realityAnalyzer.ts  (285 L)
referenceVisualResearch.ts  (592 L)
responseCache.ts  (156 L)
saveSystem.ts  (345 L)
selfInformedReference.ts  (761 L)
sessionAutoNaming.ts  (114 L)
sessionTempStorage.ts  (113 L)
sharedMemory.ts  (97 L)
subjectAnatomy.ts  (424 L)
taskIntelligence.ts  (646 L)
threeDBoundsAndCulling.ts  (216 L)
threeDClarification.ts  (298 L)
threeDGltfValidator.ts  (353 L)
threeDIntent.ts  (2611 L)
threeDLodAndRig.ts  (258 L)
threeDMotionIntent.ts  (557 L)
threeDReferenceSupport.ts  (458 L)
threeDRigRetarget.ts  (237 L)
threeDTextureAtlas.ts  (238 L)
threeDViewPlanner.ts  (1180 L)
treeAlgorithmEngine.ts  (183 L)
visionService.ts  (675 L)
visualReferenceAnalyzer.ts  (435 L)
voiceExamMode.ts  (781 L)
voiceFrPhonemizer.ts  (618 L)
voicePhonemes.ts  (280 L)
voiceProsody.ts  (221 L)
voiceStudioApi.ts  (288 L)
webActionAgent.ts  (149 L)
webResearch.ts  (535 L)
```

</details>

<details><summary>AuroraIA/application/src/services/cyber — 45 fichiers</summary>

```text
advancedNetworkEngine.ts  (155 L)
advisory.ts  (39 L)
attackGraphEngine.ts  (193 L)
autonomousInvestigator.ts  (262 L)
autonomousToolEngine.ts  (365 L)
autonomousWarRoom.ts  (328 L)
binaryAnalysisEngine.ts  (146 L)
binarySecurityAuditor.ts  (160 L)
breachChecker.ts  (153 L)
builtinLabs.ts  (169 L)
cisaKevSyncEngine.ts  (149 L)
classicalCipherAnalysis.ts  (364 L)
closedLoopPatchEngine.ts  (271 L)
cognitiveFuzzingEngine.ts  (233 L)
cryptoService.ts  (360 L)
cryptoVulnerabilities.ts  (220 L)
ctfStore.ts  (77 L)
cyberDeepReasoning.ts  (178 L)
cyberOutputManager.ts  (109 L)
dynamicAttackGraphOrchestrator.ts  (176 L)
dynamicHoneytokenEngine.ts  (132 L)
dynamicZeroDayEngine.ts  (214 L)
ebpfKernelEngine.ts  (127 L)
exploitPatchVerifier.ts  (128 L)
forensicsTools.ts  (231 L)
hashParameterParser.ts  (162 L)
hashService.ts  (182 L)
iocParser.ts  (179 L)
jwtForger.ts  (144 L)
jwtInspector.ts  (187 L)
kdfCostAnalyzer.ts  (232 L)
multiAgentWarRoomOrchestrator.ts  (165 L)
passwordAnalyzer.ts  (158 L)
postQuantumCryptoAudit.ts  (131 L)
pythonClient.ts  (136 L)
rainbowTableDemo.ts  (177 L)
sessionStateManager.ts  (134 L)
soarPlaybookEngine.ts  (124 L)
sqlInjectionSandbox.ts  (152 L)
symbolicExecutionEngine.ts  (155 L)
tlsCertInspector.ts  (346 L)
webEndpointAuditor.ts  (271 L)
wifiHandshakeSim.ts  (155 L)
zeroDayDiscoveryEngine.ts  (145 L)
zeroDayEngine.ts  (317 L)
```

</details>

<details><summary>AuroraIA/application/src/services/learning — 13 fichiers</summary>

```text
academicFormalEngine.ts  (220 L)
bacInspirationDb.ts  (201 L)
bacOfficialSearch.ts  (105 L)
bacSti2dCurriculum.ts  (345 L)
curriculumGraphSvg.ts  (86 L)
exerciseFormats.ts  (357 L)
fsrsLeitnerBridge.ts  (96 L)
knowledgeGraphBuilder.ts  (254 L)
mnemonicGenerator.ts  (202 L)
multiDocAnalyzer.ts  (270 L)
reviewQueueOptimizer.ts  (185 L)
spacedRepetition.ts  (322 L)
tutorialEngine.ts  (152 L)
```

</details>

<details><summary>AuroraIA/application/src/services/learning/tutorials — 1 fichiers</summary>

```text
physicsTutorials.ts  (333 L)
```

</details>

<details><summary>AuroraIA/application/src/services/simulator — 16 fichiers</summary>

```text
analyticIntegrators.ts  (244 L)
analyticPhenomena.ts  (673 L)
analyticSession.ts  (217 L)
chemistryReactions.ts  (154 L)
dataRecorder.ts  (237 L)
defaults.ts  (255 L)
fluidSolver.ts  (210 L)
particleSystem.ts  (177 L)
phasePortrait.ts  (200 L)
phenomena.ts  (314 L)
physicsEngine.ts  (373 L)
presets.ts  (75 L)
sceneIO.ts  (56 L)
sceneStore.ts  (638 L)
seededRandom.ts  (87 L)
types.ts  (322 L)
```

</details>

<details><summary>AuroraIA/application/src/stores — 33 fichiers</summary>

```text
academyLeaderboardStore.ts  (64 L)
academyStore.ts  (282 L)
agentRuntimeStore.ts  (241 L)
appStore.ts  (583 L)
bacSti2dSinSeed.ts  (1052 L)
calendarStore.ts  (98 L)
chatStore.ts  (277 L)
codeStreamCoreActions.ts  (120 L)
codeStreamEventLog.ts  (91 L)
codeStreamNarration.ts  (68 L)
codeStreamPreflight.ts  (38 L)
codeStreamProgress.ts  (43 L)
codeStreamRepoActions.ts  (154 L)
codeStreamRouting.ts  (69 L)
codeStreamSessions.ts  (70 L)
codeStreamStore.ts  (358 L)
codeStreamTypes.ts  (136 L)
codeWorkspaceStore.ts  (147 L)
coworkStore.ts  (104 L)
cyberLeaderboardStore.ts  (87 L)
entSessionStore.ts  (81 L)
flashcardsStore.ts  (254 L)
forgeQueueStore.ts  (212 L)
gamificationStore.ts  (106 L)
generationTrackerStore.ts  (176 L)
learningSessionStore.ts  (213 L)
lessonProgressStore.ts  (134 L)
moduleDraftsStore.ts  (77 L)
moduleHistoryStore.ts  (326 L)
moduleLogStore.ts  (45 L)
notificationStore.ts  (32 L)
promptLibraryStore.ts  (91 L)
tutorialStore.ts  (141 L)
```

</details>

<details><summary>AuroraIA/application/src/styles — 6 fichiers</summary>

```text
aurora-skin.css  (455 L)
aurora-v3-code.css  (103 L)
aurora-v4.css  (1851 L)
globals.css  (3397 L)
grimoire.css  (875 L)
manga-theme.css  (13292 L)
```

</details>

<details><summary>AuroraIA/application/src/types — 1 fichiers</summary>

```text
app.ts  (404 L)
```

</details>

<details><summary>AuroraIA/application/src/utils — 52 fichiers</summary>

```text
announceText.ts  (133 L)
backup.ts  (90 L)
blobStore.ts  (115 L)
buildRecovery.ts  (106 L)
coalesceTracker.ts  (47 L)
codeDownload.ts  (71 L)
comfyui.ts  (271 L)
dailyTip.ts  (109 L)
device.ts  (178 L)
docxExtract.ts  (16 L)
errors.ts  (120 L)
exportAnki.ts  (166 L)
exportForgeBundle.ts  (104 L)
exportPdf.ts  (153 L)
fluxKontextWorkflow.ts  (1071 L)
fluxWorkflow.ts  (881 L)
gameDetection.ts  (230 L)
imageDownload.ts  (338 L)
imagePromptParser.ts  (514 L)
kontextInstructionTranslator.ts  (395 L)
mediaLinks.ts  (212 L)
mobileDownload.ts  (91 L)
modelContext.ts  (56 L)
multimodalContext.ts  (277 L)
namedEntityEnrichment.ts  (200 L)
notificationBus.ts  (187 L)
outputScanner.ts  (91 L)
pdfExtract.ts  (77 L)
pixelArtEnforcer.ts  (252 L)
promptHistory.ts  (67 L)
quickNav.ts  (71 L)
randomChatStarters.ts  (26 L)
randomCreativePrompts.ts  (111 L)
referenceMedia.ts  (80 L)
runtime.ts  (131 L)
serviceTransitions.ts  (55 L)
simpleDiff.ts  (59 L)
slashCommands.ts  (163 L)
speakify.ts  (389 L)
streak.ts  (61 L)
subjectDetection.ts  (59 L)
tabLifecycle.ts  (84 L)
textCleaner.ts  (257 L)
textFileExtract.ts  (77 L)
theme.ts  (42 L)
titleInference.ts  (38 L)
uiSkin.ts  (89 L)
uiSkinViews.ts  (17 L)
upscaleImage.ts  (105 L)
voiceCommands.ts  (76 L)
voiceCommandsCore.ts  (48 L)
voiceSummary.ts  (24 L)
```

</details>

<details><summary>AuroraIA/application/src/views — 72 fichiers</summary>

```text
AuroraCoworkView.tsx  (1701 L)
AuroraV13DView.tsx  (605 L)
AuroraV1AcademyMobile.tsx  (434 L)
AuroraV1AcademyView.tsx  (1752 L)
AuroraV1ChatView.tsx  (1085 L)
AuroraV1CodeView.tsx  (393 L)
AuroraV1CoworkView.tsx  (564 L)
AuroraV1CyberView.tsx  (1334 L)
AuroraV1DrawingView.tsx  (621 L)
AuroraV1ImageView.tsx  (941 L)
AuroraV1VoiceView.tsx  (220 L)
AuroraV33DView.tsx  (184 L)
AuroraV3AcademyView.tsx  (213 L)
AuroraV3ChatView.tsx  (843 L)
AuroraV3CodeView.tsx  (180 L)
AuroraV3CoworkView.tsx  (327 L)
AuroraV3CyberView.tsx  (373 L)
AuroraV3DrawingView.tsx  (398 L)
AuroraV3ImageView.tsx  (544 L)
AuroraV3TeamManager.tsx  (176 L)
AuroraV3VoiceView.tsx  (249 L)
AuroraV4AcademyView.tsx  (1344 L)
AuroraV4ChatView.tsx  (1536 L)
AuroraV4CyberView.tsx  (1978 L)
AuroraV4DrawingView.tsx  (904 L)
AuroraV4ImageView.tsx  (1127 L)
CharacterForgeOverlay.tsx  (546 L)
CodeView.tsx  (398 L)
ConversationView.tsx  (1330 L)
CyberView.tsx  (194 L)
DrawingView.tsx  (1281 L)
ImageView.tsx  (1692 L)
LearningView.tsx  (258 L)
MangaAcademyView.tsx  (2314 L)
MangaChatView.tsx  (1111 L)
MangaCyberView.tsx  (795 L)
MangaDrawingView.tsx  (564 L)
MangaImageView.tsx  (822 L)
ModelView.tsx  (5599 L)
VoiceCopilotView.tsx  (2754 L)
auroraV1CodeHelpers.ts  (97 L)
auroraV1CodeLiveView.tsx  (90 L)
auroraV1CodeMachinePanel.tsx  (16 L)
auroraV1CodeOutputHeader.tsx  (100 L)
auroraV1CodeOutputPane.tsx  (356 L)
auroraV1CodeOverlays.tsx  (304 L)
auroraV1CodePreviewFrame.tsx  (186 L)
auroraV1CodePreviewPane.tsx  (129 L)
auroraV1CodePrimitives.tsx  (15 L)
auroraV1CodeSidebar.tsx  (256 L)
codeStudioViewer.tsx  (196 L)
codeViewChrome.tsx  (55 L)
codeViewControlActions.tsx  (193 L)
codeViewControlPanel.tsx  (350 L)
codeViewControlStatusPanels.tsx  (212 L)
codeViewDeliveryPanel.tsx  (399 L)
codeViewFullscreenViewer.tsx  (277 L)
codeViewGeneration.ts  (392 L)
codeViewGenerationCallbacks.ts  (103 L)
codeViewGenerationContext.ts  (114 L)
codeViewInspectorPanels.tsx  (349 L)
codeViewLanguage.ts  (41 L)
codeViewPreviewHeuristics.ts  (12 L)
codeViewPreviewPanel.tsx  (225 L)
codeViewPreviewStage.tsx  (152 L)
codeViewSearch.ts  (10 L)
codeViewShellHelpers.ts  (91 L)
codeViewVisualCorrectionLoop.ts  (140 L)
codeViewWorkspaceAtelier.tsx  (229 L)
codeViewWorkspacePanels.tsx  (215 L)
useCodeViewActions.ts  (130 L)
useCodeViewWorkspacePersistence.ts  (173 L)
```

</details>

<details><summary>AuroraIA/application/src/views/cyber — 20 fichiers</summary>

```text
AttackGraphLab.tsx  (280 L)
AutonomousInvestigatorLab.tsx  (262 L)
BinaryDisassemblyLab.tsx  (175 L)
CTFLab.tsx  (298 L)
CryptoLab.tsx  (799 L)
DeepReasoningLab.tsx  (276 L)
DynamicZeroDayLab.tsx  (304 L)
EbpfKernelLab.tsx  (144 L)
ForensicsLab.tsx  (382 L)
HashLab.tsx  (361 L)
NetworkLab.tsx  (526 L)
PasswordLab.tsx  (406 L)
SoarPlaybookLab.tsx  (144 L)
SteganographyLab.tsx  (348 L)
SymbolicExecutionLab.tsx  (196 L)
ThreatIntelLab.tsx  (427 L)
WarRoomLab.tsx  (344 L)
WebAuditorLab.tsx  (277 L)
WebSecLab.tsx  (548 L)
ZeroDayLab.tsx  (296 L)
```

</details>

<details><summary>AuroraIA/application/src/views/learning — 25 fichiers</summary>

```text
AcademicIntakeWizard.tsx  (316 L)
AcademyTutorPanel.tsx  (599 L)
CoursesPanel.tsx  (612 L)
DailyChallenge.tsx  (664 L)
Dashboard.tsx  (467 L)
FichesPanel.tsx  (2269 L)
Hub.tsx  (454 L)
LabAstronomy.tsx  (509 L)
LabChemistry.tsx  (605 L)
LabCourses.tsx  (839 L)
LabElectronics.tsx  (814 L)
LabMath.tsx  (338 L)
LabModeling.tsx  (465 L)
LabModelism.tsx  (376 L)
LabPhysics.tsx  (753 L)
MapPreview.tsx  (182 L)
ParcoursActiveSession.tsx  (3589 L)
ParcoursAssistantBubble.tsx  (489 L)
ParcoursBankDrawer.tsx  (203 L)
ParcoursPanel.tsx  (914 L)
QuizPanel.tsx  (1544 L)
VideoAnalysisPanel.tsx  (452 L)
sharedComponents.tsx  (417 L)
types.ts  (108 L)
utils.ts  (519 L)
```

</details>

<details><summary>AuroraIA/application/ui — 2 fichiers</summary>

```text
style.css  (237 L)
viewer.js  (405 L)
```

</details>

<details><summary>AuroraIA/audit/cycle-01 — 9 fichiers</summary>

```text
bridge-imports.json  (1 L)
current-typescript-summary.json  (9 L)
dependencies-summary.json  (106 L)
ollama-inventory.json  (198 L)
reviews.json  (1080 L)
route-import-execution.json  (106 L)
runtime-routes.json  (3326 L)
summary.json  (35 L)
typescript-summary.json  (9 L)
```

</details>

<details><summary>AuroraIA/audit/cycle-01-resilience — 4 fichiers</summary>

```text
hardware.json  (22 L)
measurements.json  (56 L)
runtime-routes.json  (3326 L)
supplemental-summary.json  (40 L)
```

</details>

<details><summary>AuroraIA/audit/cycle-01-resilience/after — 1 fichiers</summary>

```text
summary.json  (26 L)
```

</details>

<details><summary>AuroraIA/audit/cycle-01-resilience/before — 4 fichiers</summary>

```text
dependencies-summary.json  (106 L)
runtime-routes.json  (3326 L)
summary.json  (35 L)
typescript-summary.json  (9 L)
```

</details>

<details><summary>AuroraIA/audit/cycle-01/current — 1 fichiers</summary>

```text
summary.json  (26 L)
```

</details>

<details><summary>AuroraIA/audit/cycle-02-media — 3 fichiers</summary>

```text
image-structure-benchmark.json  (207 L)
svg-browser-measurements.json  (81 L)
verification.json  (42 L)
```

</details>

<details><summary>AuroraIA/auto_rl — 48 fichiers</summary>

```text
__init__.py  (3 L)
adapters.py  (121 L)
autonomous_session.py  (126 L)
autonomous_train.py  (177 L)
backends.py  (325 L)
campaign.py  (132 L)
challenge_curriculum.py  (181 L)
cli.py  (135 L)
cloud.py  (261 L)
cloud_worker.py  (178 L)
comfy_backend.py  (130 L)
config.py  (133 L)
control.py  (426 L)
curriculum.py  (347 L)
dashboard_extras.js  (73 L)
diagnose_3d.py  (40 L)
evaluation.py  (166 L)
failure_memory.py  (135 L)
hymotion_infer.py  (34 L)
image_runtime.py  (70 L)
integration.py  (250 L)
judges.py  (288 L)
kaggle_bridge.py  (43 L)
learning_curriculum.py  (79 L)
lineage.py  (111 L)
lora.py  (92 L)
media.py  (105 L)
motion_viewer.py  (25 L)
parallel_preferences.py  (96 L)
photo_queue.py  (240 L)
preference_cycle.py  (484 L)
preference_train.py  (242 L)
previews.py  (59 L)
render_mesh.py  (65 L)
resources.py  (152 L)
results.py  (30 L)
rollout_cache.py  (43 L)
runner.py  (436 L)
runtime.py  (92 L)
sandbox.py  (116 L)
serve.py  (132 L)
storage.py  (159 L)
strategy.py  (105 L)
surrogate.py  (66 L)
temporal_backend.py  (136 L)
temporal_judges.py  (72 L)
temporal_tasks.py  (87 L)
versions.py  (78 L)
```

</details>

<details><summary>AuroraIA/auto_rl/backups — 3 fichiers</summary>

```text
aurora-universal-trainer.pre_auto_rl.py  (100 L)
cycle_app.pre_auto_rl.py  (323 L)
cycle_generator_universal.pre_auto_rl.py  (202 L)
```

</details>

<details><summary>AuroraIA/auto_rl/backups/repair-20260912-115413 — 26 fichiers</summary>

```text
__init__.py  (3 L)
adapters.py  (121 L)
aurora_trellis_wrapper.py  (561 L)
backends.py  (283 L)
bridge_server.py  (16725 L)
cli.py  (102 L)
cloud.py  (230 L)
cloud_worker.py  (169 L)
config.py  (91 L)
conversationOrchestrator.ts  (785 L)
cycle_app.py  (247 L)
evaluation.py  (106 L)
judges.py  (248 L)
kaggle_bridge.py  (43 L)
lora.py  (77 L)
photo_queue.py  (195 L)
preference_cycle.py  (338 L)
preference_train.py  (192 L)
render_mesh.py  (65 L)
results.py  (30 L)
runner.py  (412 L)
sandbox.py  (116 L)
storage.py  (154 L)
useTauri.ts  (1841 L)
voice_service.py  (1098 L)
webActionAgent.ts  (149 L)
```

</details>

<details><summary>AuroraIA/extension_chrome — 5 fichiers</summary>

```text
background.js  (388 L)
content.js  (50 L)
manifest.json  (53 L)
options.js  (48 L)
popup.js  (50 L)
```

</details>

<details><summary>AuroraIA/kaggle_sync/dataset — 1 fichiers</summary>

```text
dataset-metadata.json  (9 L)
```

</details>

<details><summary>AuroraIA/kaggle_sync/kernel — 2 fichiers</summary>

```text
kernel-metadata.json  (14 L)
train.py  (118 L)
```

</details>

<details><summary>AuroraIA/scripts — 4 fichiers</summary>

```text
aurora-status-watcher.sh  (45 L)
launch-aurora-desktop.sh  (40 L)
publish-live-link.sh  (62 L)
verify-tunnel-url.sh  (66 L)
```

</details>

<details><summary>AuroraIA/scripts/3d_tools — 4 fichiers</summary>

```text
compose_caine_scene.py  (59 L)
depth_to_glb.py  (62 L)
make_vr_environment.py  (74 L)
ply_to_mesh.py  (41 L)
```

</details>

<details><summary>AuroraIA/scripts/admin — 11 fichiers</summary>

```text
bump-extension-version.py  (79 L)
clean-cruft.bat  (90 L)
clean_try.py  (21 L)
extract_all.sh  (27 L)
extract_all_clean.sh  (38 L)
extract_blueprint.py  (82 L)
extract_remaining.sh  (19 L)
kill-orphan-tunnel.bat  (34 L)
push-to-github.bat  (45 L)
register_all.py  (43 L)
update_meta.py  (7 L)
```

</details>

<details><summary>AuroraIA/scripts/audit — 6 fichiers</summary>

```text
inventory.py  (176 L)
relationships.py  (92 L)
runtime_routes.py  (47 L)
supplemental_inventory.py  (74 L)
test_inventory.py  (51 L)
typescript.mjs  (81 L)
```

</details>

<details><summary>AuroraIA/scripts/fixes — 5 fichiers</summary>

```text
fix_image_endpoint.py  (30 L)
fix_image_transfer.py  (50 L)
fix_os_bug.py  (19 L)
fix_requests_scope.py  (23 L)
fix_tunnel_sync.py  (11 L)
```

</details>

<details><summary>AuroraIA/scripts/generation — 11 fichiers</summary>

```text
gen_scene_images.py  (28 L)
generate_clean_env.py  (15 L)
generate_happy_local.py  (17 L)
launch_happy_definitive.py  (101 L)
launch_happy_direct_trellis.py  (75 L)
launch_max_3d.py  (69 L)
launch_max_3d_v2.py  (61 L)
launch_video_test.py  (59 L)
run_trellis_direct.py  (29 L)
run_trellis_scene.py  (47 L)
run_workflow.py  (15 L)
```

</details>

<details><summary>AuroraIA/scripts/linux — 8 fichiers</summary>

```text
aurora-first-run.sh  (111 L)
bootstrap-ubuntu2404.sh  (133 L)
install-aurora-stack.sh  (118 L)
install-comfyui.sh  (51 L)
install-hunyuan3d.sh  (95 L)
install-ollama-models.sh  (42 L)
install-trellis2.sh  (94 L)
verify-linux-stack.sh  (105 L)
```

</details>

<details><summary>AuroraIA/scripts/patches — 39 fichiers</summary>

```text
patch.py  (9 L)
patch_bridge.py  (41 L)
patch_bridge2.py  (45 L)
patch_bridge_error.py  (33 L)
patch_bridge_remote.py  (28 L)
patch_bridge_tools.py  (74 L)
patch_cli.py  (19 L)
patch_heartbeat.py  (31 L)
patch_heartbeat_safe.py  (25 L)
patch_image_tool.py  (70 L)
patch_mcp_integration.py  (105 L)
patch_mission.py  (190 L)
patch_permissions_fs.py  (72 L)
patch_permissions_fs2.py  (23 L)
patch_permissions_fs3.py  (21 L)
patch_pipeline.py  (2 L)
patch_prompt_mcp.py  (23 L)
patch_run_sudo.py  (77 L)
patch_server_critical_fixes.py  (49 L)
patch_server_final_reply.py  (20 L)
patch_server_hide_json.py  (46 L)
patch_server_no_thought_tokens.py  (47 L)
patch_sse_buffer.py  (16 L)
patch_sse_heartbeat.py  (47 L)
patch_sudo_and_prompt.py  (31 L)
patch_tool_parsing.py  (21 L)
patch_tools_fs.py  (60 L)
patch_transfer_dir.py  (26 L)
patch_trust.py  (2 L)
patch_trust2.py  (10 L)
patch_unbounded.py  (109 L)
patch_workspace_security.py  (57 L)
scratch_patch_cli.py  (17 L)
scratch_patch_client.py  (27 L)
scratch_patch_display.py  (287 L)
scratch_patch_interactive.py  (41 L)
scratch_patch_interactive_agi.py  (56 L)
scratch_patch_interactive_jobia.py  (47 L)
scratch_patch_interactive_nexus.py  (47 L)
```

</details>

<details><summary>AuroraIA/scripts/tests — 6 fichiers</summary>

```text
cdp_forge_test.mjs  (74 L)
cdp_jeu_test.mjs  (83 L)
cdp_tunnel_test.mjs  (183 L)
cdp_tunnel_test_3d.mjs  (192 L)
cdp_tutor_img_test.mjs  (55 L)
cdp_tutor_test.mjs  (62 L)
```

</details>

<details><summary>AuroraIA/scripts/training — 1 fichiers</summary>

```text
aurora-universal-trainer.py  (5 L)
```

</details>

<details><summary>AuroraIA/scripts/utils — 3 fichiers</summary>

```text
check_both_buttons.py  (100 L)
check_charger.py  (84 L)
check_tunnel.py  (72 L)
```

</details>

<details><summary>AuroraIA/scripts/workflow — 4 fichiers</summary>

```text
cycle_generator_3d.py  (56 L)
cycle_generator_universal.py  (13 L)
supervise_parcours.py  (268 L)
supervise_v2.py  (203 L)
```

</details>

<details><summary>AuroraIA/tests_agi — 7 fichiers</summary>

```text
test_blender_geometry_contract.py  (48 L)
test_cli_resilience.py  (258 L)
test_failure_replay_contract.py  (38 L)
test_hunyuan_hardware.py  (47 L)
test_hunyuan_quality_gate.py  (121 L)
test_image_benchmark_contract.py  (68 L)
test_swarm.py  (74 L)
```

</details>

<details><summary>AuroraIA/tests_auto_rl — 12 fichiers</summary>

```text
test_agent.py  (17 L)
test_direct.py  (25 L)
test_direct2.py  (12 L)
test_direct3.py  (25 L)
test_dns_patch.py  (23 L)
test_mac_client.py  (35 L)
test_mission.py  (16 L)
test_mission2.py  (3 L)
test_pty.py  (25 L)
test_sse_buffer.py  (19 L)
test_sse_local.py  (12 L)
test_thread_pty.py  (24 L)
```

</details>

<details><summary>AuroraIA/tools — 4 fichiers</summary>

```text
free-aurora-ports.ps1  (61 L)
mem_monitor.py  (55 L)
stability-fix.ps1  (80 L)
wait-for-tunnel.ps1  (23 L)
```

</details>

<details><summary>aurora-remote-cli/. — 26 fichiers</summary>

```text
apply_dns_patch.py  (39 L)
debug_client.py  (16 L)
fix_client_syntax.py  (20 L)
fix_syntax.py  (13 L)
install.ps1  (43 L)
install.sh  (56 L)
patch_aurora_ui.py  (30 L)
patch_client_cache.py  (17 L)
patch_client_timer.py  (23 L)
patch_client_ui.py  (118 L)
patch_cmds.py  (39 L)
patch_display.py  (65 L)
patch_downloads.py  (52 L)
patch_file_transfer.py  (26 L)
patch_mission_ui.py  (35 L)
patch_mission_ui2.py  (118 L)
patch_prompt.py  (70 L)
patch_remote_exec.py  (54 L)
patch_ui_title.py  (30 L)
patch_workspace_cli.py  (14 L)
patch_workspace_interactive.py  (14 L)
pyproject.toml  (30 L)
setup.py  (19 L)
test_print.py  (4 L)
test_rich_status.py  (10 L)
test_ui.py  (11 L)
```

</details>

<details><summary>aurora-remote-cli/aurora_cli — 10 fichiers</summary>

```text
__init__.py  (2 L)
__main__.py  (3 L)
cli.py  (265 L)
client.py  (285 L)
config.py  (70 L)
display.py  (134 L)
interactive.py  (477 L)
interactive_patch.py  (86 L)
mission.py  (258 L)
transfers.py  (101 L)
```

</details>

<details><summary>aurora-remote-cli/aurora_cli/core — 2 fichiers</summary>

```text
jobia.py  (99 L)
paths.py  (43 L)
```

</details>

<details><summary>aurora-remote-cli/tests — 3 fichiers</summary>

```text
test_client_config.py  (69 L)
test_connect_auth.py  (82 L)
test_stream_recovery.py  (179 L)
```

</details>

#### Complément : HTML, extensions natives et configuration de déploiement

Ces fichiers complètent les sources Python/TypeScript/Rust ; les headers et kernels contribuent aux dépendances natives des moteurs. Leur présence ne prouve pas qu’ils ont été recompilés pour chaque machine.

<details><summary>AuroraIA/_design — complément de 4 fichiers</summary>

```text
aurora_apple_product_demo.html  (528 L)
aurora_coca_cola_demo.html  (552 L)
aurora_v1.html  (123 L)
aurora_v3.html  (93 L)
```

</details>

<details><summary>AuroraIA/application — complément de 2 fichiers</summary>

```text
aurora_viewer.html  (285 L)
index.html  (80 L)
```

</details>

<details><summary>AuroraIA/application/aurora-connect-extension — complément de 2 fichiers</summary>

```text
options.html  (51 L)
popup.html  (72 L)
```

</details>

<details><summary>AuroraIA/application/cloud — complément de 1 fichiers</summary>

```text
requirements.txt  (5 L)
```

</details>

<details><summary>AuroraIA/application/extension — complément de 3 fichiers</summary>

```text
options.html  (51 L)
popup-credentials.html  (112 L)
popup.html  (111 L)
```

</details>

<details><summary>AuroraIA/application/python-services — complément de 1 fichiers</summary>

```text
requirements.txt  (58 L)
```

</details>

<details><summary>AuroraIA/application/python-services/_hy3dpaint/DifferentiableRenderer — complément de 1 fichiers</summary>

```text
mesh_inpaint_processor.cpp  (398 L)
```

</details>

<details><summary>AuroraIA/application/python-services/_hy3dpaint/cfgs — complément de 1 fichiers</summary>

```text
hunyuan-paint-pbr.yaml  (52 L)
```

</details>

<details><summary>AuroraIA/application/python-services/_hy3dpaint/custom_rasterizer/lib/custom_rasterizer_kernel — complément de 4 fichiers</summary>

```text
grid_neighbor.cpp  (574 L)
rasterizer.cpp  (139 L)
rasterizer.h  (58 L)
rasterizer_gpu.cu  (127 L)
```

</details>

<details><summary>AuroraIA/application/python-services/_patches — complément de 1 fichiers</summary>

```text
custom_rasterizer_rasterizer.h  (59 L)
```

</details>

<details><summary>AuroraIA/application/python-services/_patches/hy3dpaint_2.1 — complément de 2 fichiers</summary>

```text
rasterizer.h  (58 L)
rasterizer_gpu.cu  (127 L)
```

</details>

<details><summary>AuroraIA/application/python-services/aurora_code — complément de 1 fichiers</summary>

```text
PREUVE_generation_propre.html  (100 L)
```

</details>

<details><summary>AuroraIA/application/scripts/code_harness — complément de 1 fichiers</summary>

```text
visual_shell.html  (19 L)
```

</details>

<details><summary>AuroraIA/application/ui — complément de 1 fichiers</summary>

```text
index.html  (73 L)
```

</details>

<details><summary>AuroraIA/auto_rl — complément de 1 fichiers</summary>

```text
dashboard.html  (56 L)
```

</details>

<details><summary>AuroraIA/extension_chrome — complément de 2 fichiers</summary>

```text
options.html  (51 L)
popup.html  (72 L)
```

</details>

### 19.5 Catalogue de migration des Markdown

Les contenus d’origine sont tous dans l’archive vérifiée. Les instructions fonctionnelles sont intégralement incorporées ; les rapports historiques sont synthétisés dans les sections correspondantes.

| Ancien chemin | Traitement |
|---|---|
| `AuroraIA/.claude/3d-quality-loop.md` | Archivé puis retiré ; synthèse dans le maître |
| `AuroraIA/.claude/agent-tracker/README.md` | Archivé puis retiré ; synthèse dans le maître |
| `AuroraIA/.claude/agents/3d-lead.md` | Instructions intégrales dans le maître + export de compatibilité |
| `AuroraIA/.claude/agents/3d-mesh-postprocessor.md` | Instructions intégrales dans le maître + export de compatibilité |
| `AuroraIA/.claude/agents/3d-motion-rigger.md` | Instructions intégrales dans le maître + export de compatibilité |
| `AuroraIA/.claude/agents/3d-pipeline-router.md` | Instructions intégrales dans le maître + export de compatibilité |
| `AuroraIA/.claude/agents/3d-quality-rescuer.md` | Instructions intégrales dans le maître + export de compatibilité |
| `AuroraIA/.claude/agents/EXAMPLES.md` | Remplacé par un export de compatibilité du maître |
| `AuroraIA/.claude/agents/README.md` | Remplacé par un export de compatibilité du maître |
| `AuroraIA/.claude/agents/aurora-orchestrator.md` | Instructions intégrales dans le maître + export de compatibilité |
| `AuroraIA/.claude/agents/bridge-doctor.md` | Instructions intégrales dans le maître + export de compatibilité |
| `AuroraIA/.claude/agents/code-design-architect.md` | Instructions intégrales dans le maître + export de compatibilité |
| `AuroraIA/.claude/agents/code-fidelity-auditor.md` | Instructions intégrales dans le maître + export de compatibilité |
| `AuroraIA/.claude/agents/code-lead.md` | Instructions intégrales dans le maître + export de compatibilité |
| `AuroraIA/.claude/agents/code-sandbox-runner.md` | Instructions intégrales dans le maître + export de compatibilité |
| `AuroraIA/.claude/agents/conversation-lead.md` | Instructions intégrales dans le maître + export de compatibilité |
| `AuroraIA/.claude/agents/conversation-pipeline-tuner.md` | Instructions intégrales dans le maître + export de compatibilité |
| `AuroraIA/.claude/agents/cowork-connector-keeper.md` | Instructions intégrales dans le maître + export de compatibilité |
| `AuroraIA/.claude/agents/cowork-lead.md` | Instructions intégrales dans le maître + export de compatibilité |
| `AuroraIA/.claude/agents/cowork-orchestrator-tuner.md` | Instructions intégrales dans le maître + export de compatibilité |
| `AuroraIA/.claude/agents/cowork-safety-auditor.md` | Instructions intégrales dans le maître + export de compatibilité |
| `AuroraIA/.claude/agents/cyber-lab-builder.md` | Instructions intégrales dans le maître + export de compatibilité |
| `AuroraIA/.claude/agents/cyber-lead.md` | Instructions intégrales dans le maître + export de compatibilité |
| `AuroraIA/.claude/agents/cyber-pyops-keeper.md` | Instructions intégrales dans le maître + export de compatibilité |
| `AuroraIA/.claude/agents/drawing-lead.md` | Instructions intégrales dans le maître + export de compatibilité |
| `AuroraIA/.claude/agents/drawing-sketch-interpreter.md` | Instructions intégrales dans le maître + export de compatibilité |
| `AuroraIA/.claude/agents/image-flux-stylist.md` | Instructions intégrales dans le maître + export de compatibilité |
| `AuroraIA/.claude/agents/image-lead.md` | Instructions intégrales dans le maître + export de compatibilité |
| `AuroraIA/.claude/agents/image-reference-researcher.md` | Instructions intégrales dans le maître + export de compatibilité |
| `AuroraIA/.claude/agents/learning-bac-curator.md` | Instructions intégrales dans le maître + export de compatibilité |
| `AuroraIA/.claude/agents/learning-lead.md` | Instructions intégrales dans le maître + export de compatibilité |
| `AuroraIA/.claude/agents/learning-quiz-verifier.md` | Instructions intégrales dans le maître + export de compatibilité |
| `AuroraIA/.claude/agents/simulator-lead.md` | Instructions intégrales dans le maître + export de compatibilité |
| `AuroraIA/.claude/agents/simulator-physics-engine.md` | Instructions intégrales dans le maître + export de compatibilité |
| `AuroraIA/.claude/agents/simulator-scene-io.md` | Instructions intégrales dans le maître + export de compatibilité |
| `AuroraIA/.claude/agents/tunnel-validator.md` | Instructions intégrales dans le maître + export de compatibilité |
| `AuroraIA/.claude/agents/video-lead.md` | Instructions intégrales dans le maître + export de compatibilité |
| `AuroraIA/.claude/agents/video-motion-director.md` | Instructions intégrales dans le maître + export de compatibilité |
| `AuroraIA/.claude/agents/video-talking-head.md` | Instructions intégrales dans le maître + export de compatibilité |
| `AuroraIA/.claude/agents/voice-lead.md` | Instructions intégrales dans le maître + export de compatibilité |
| `AuroraIA/.claude/agents/voice-lipsync.md` | Instructions intégrales dans le maître + export de compatibilité |
| `AuroraIA/.claude/agents/voice-tts-stt-tuner.md` | Instructions intégrales dans le maître + export de compatibilité |
| `AuroraIA/.claude/agents/web-action-runner.md` | Instructions intégrales dans le maître + export de compatibilité |
| `AuroraIA/.claude/ci/README.md` | Archivé puis retiré ; synthèse dans le maître |
| `AuroraIA/.claude/commands/aurora-3d-pipeline.md` | Instructions intégrales dans le maître + export de compatibilité |
| `AuroraIA/.claude/commands/aurora-3d-run-pipeline.md` | Instructions intégrales dans le maître + export de compatibilité |
| `AuroraIA/.claude/commands/aurora-3d-runs.md` | Instructions intégrales dans le maître + export de compatibilité |
| `AuroraIA/.claude/commands/aurora-3d-viewer.md` | Instructions intégrales dans le maître + export de compatibilité |
| `AuroraIA/.claude/commands/aurora-agents-list.md` | Instructions intégrales dans le maître + export de compatibilité |
| `AuroraIA/.claude/commands/aurora-archive-stale.md` | Instructions intégrales dans le maître + export de compatibilité |
| `AuroraIA/.claude/commands/aurora-bake-colors.md` | Instructions intégrales dans le maître + export de compatibilité |
| `AuroraIA/.claude/commands/aurora-batch-rescue.md` | Instructions intégrales dans le maître + export de compatibilité |
| `AuroraIA/.claude/commands/aurora-changelog.md` | Instructions intégrales dans le maître + export de compatibilité |
| `AuroraIA/.claude/commands/aurora-cleanup-outputs.md` | Instructions intégrales dans le maître + export de compatibilité |
| `AuroraIA/.claude/commands/aurora-color-diagnostic.md` | Instructions intégrales dans le maître + export de compatibilité |
| `AuroraIA/.claude/commands/aurora-coverage.md` | Instructions intégrales dans le maître + export de compatibilité |
| `AuroraIA/.claude/commands/aurora-dashboard.md` | Instructions intégrales dans le maître + export de compatibilité |
| `AuroraIA/.claude/commands/aurora-dispatch.md` | Instructions intégrales dans le maître + export de compatibilité |
| `AuroraIA/.claude/commands/aurora-env.md` | Instructions intégrales dans le maître + export de compatibilité |
| `AuroraIA/.claude/commands/aurora-handoff.md` | Instructions intégrales dans le maître + export de compatibilité |
| `AuroraIA/.claude/commands/aurora-mesh-compare.md` | Instructions intégrales dans le maître + export de compatibilité |
| `AuroraIA/.claude/commands/aurora-mesh-rescue.md` | Instructions intégrales dans le maître + export de compatibilité |
| `AuroraIA/.claude/commands/aurora-mesh-score.md` | Instructions intégrales dans le maître + export de compatibilité |
| `AuroraIA/.claude/commands/aurora-mesh-sharpen.md` | Instructions intégrales dans le maître + export de compatibilité |
| `AuroraIA/.claude/commands/aurora-mesh-validate.md` | Instructions intégrales dans le maître + export de compatibilité |
| `AuroraIA/.claude/commands/aurora-metrics.md` | Instructions intégrales dans le maître + export de compatibilité |
| `AuroraIA/.claude/commands/aurora-precommit-install.md` | Instructions intégrales dans le maître + export de compatibilité |
| `AuroraIA/.claude/commands/aurora-self-test.md` | Instructions intégrales dans le maître + export de compatibilité |
| `AuroraIA/.claude/commands/aurora-ship-it.md` | Instructions intégrales dans le maître + export de compatibilité |
| `AuroraIA/.claude/commands/aurora-status.md` | Instructions intégrales dans le maître + export de compatibilité |
| `AuroraIA/.claude/commands/aurora-tracker-query.md` | Instructions intégrales dans le maître + export de compatibilité |
| `AuroraIA/.claude/commands/aurora-validate.md` | Instructions intégrales dans le maître + export de compatibilité |
| `AuroraIA/.claude/commands/aurora-watchdog.md` | Instructions intégrales dans le maître + export de compatibilité |
| `AuroraIA/.claude/git-hooks/README.md` | Archivé puis retiré ; synthèse dans le maître |
| `AuroraIA/AGENT_SYSTEM.md` | Remplacé par un export de compatibilité du maître |
| `AuroraIA/AURORA_CLI_CONTEXT.md` | Archivé puis retiré ; synthèse dans le maître |
| `AuroraIA/CHANGELOG.md` | Historique généré depuis Git, conservé pour le self-test ; aucun rôle de référence architecturale |
| `AuroraIA/README.md` | Remplacé par un export de compatibilité du maître |
| `AuroraIA/_design/3d_4cats_run_status.md` | Archivé puis retiré ; synthèse dans le maître |
| `AuroraIA/_design/MIGRATION_PLAN.md` | Archivé puis retiré ; synthèse dans le maître |
| `AuroraIA/_design/pronote_phase2_spec.md` | Archivé puis retiré ; synthèse dans le maître |
| `AuroraIA/_design/pronote_phase3_credential_autologin.md` | Archivé puis retiré ; synthèse dans le maître |
| `AuroraIA/_dev/expert_uplift_report.md` | Archivé puis retiré ; synthèse dans le maître |
| `AuroraIA/_dev/uplift_proposals/code/codeIntent.md` | Archivé puis retiré ; synthèse dans le maître |
| `AuroraIA/_dev/uplift_proposals/code/codeMissionControl.md` | Archivé puis retiré ; synthèse dans le maître |
| `AuroraIA/_dev/uplift_proposals/code/codeOrchestrator.md` | Archivé puis retiré ; synthèse dans le maître |
| `AuroraIA/_dev/uplift_proposals/code/codeReasoningEngine.md` | Archivé puis retiré ; synthèse dans le maître |
| `AuroraIA/_dev/uplift_proposals/conversation/conversationOrchestrator.md` | Archivé puis retiré ; synthèse dans le maître |
| `AuroraIA/_dev/uplift_proposals/drawing/characterForge.md` | Archivé puis retiré ; synthèse dans le maître |
| `AuroraIA/_dev/uplift_proposals/learning/academicContentVerification.md` | Archivé puis retiré ; synthèse dans le maître |
| `AuroraIA/_dev/uplift_proposals/threeD/threeDIntent.md` | Archivé puis retiré ; synthèse dans le maître |
| `AuroraIA/_dev/uplift_proposals/threeD/threeDViewPlanner.md` | Archivé puis retiré ; synthèse dans le maître |
| `AuroraIA/application/AMELIORATIONS_MODELES_MODULES.md` | Archivé puis retiré ; synthèse dans le maître |
| `AuroraIA/application/AUDIT_MODULE_CODE.md` | Archivé puis retiré ; synthèse dans le maître |
| `AuroraIA/application/AURORA_IMPROVEMENTS.md` | Archivé puis retiré ; synthèse dans le maître |
| `AuroraIA/application/CLOUD_DEPLOY.md` | Archivé puis retiré ; synthèse dans le maître |
| `AuroraIA/application/MISSION_MODULE_CODE.md` | Archivé puis retiré ; synthèse dans le maître |
| `AuroraIA/application/PROMPT_REFONTE_MODULE_CODE.md` | Archivé puis retiré ; synthèse dans le maître |
| `AuroraIA/application/PROMPT_REFONTE_MODULE_CONVERSATION.md` | Archivé puis retiré ; synthèse dans le maître |
| `AuroraIA/application/PROMPT_REFONTE_MODULE_VIDEO.md` | Archivé puis retiré ; synthèse dans le maître |
| `AuroraIA/application/PROMPT_STOCKAGE_ET_MODELES_VIDEO.md` | Archivé puis retiré ; synthèse dans le maître |
| `AuroraIA/application/REFONTE_CODE_JOURNAL.md` | Archivé puis retiré ; synthèse dans le maître |
| `AuroraIA/application/REFONTE_VIDEO_JOURNAL.md` | Archivé puis retiré ; synthèse dans le maître |
| `AuroraIA/application/REPRISE_JUAN_OF_BIKE_IA.md` | Archivé puis retiré ; synthèse dans le maître |
| `AuroraIA/application/RUNPOD_A100_SESSION_STATUS.md` | Archivé puis retiré ; synthèse dans le maître |
| `AuroraIA/application/STRATEGIE_VIDEO_2026.md` | Archivé puis retiré ; synthèse dans le maître |
| `AuroraIA/application/Task.md` | Archivé puis retiré ; synthèse dans le maître |
| `AuroraIA/application/VERIFICATION_REFONTE_CODE.md` | Archivé puis retiré ; synthèse dans le maître |
| `AuroraIA/application/aurora-connect-extension/README.md` | Archivé puis retiré ; synthèse dans le maître |
| `AuroraIA/application/aurora-mobile-bridge/README.md` | Archivé puis retiré ; synthèse dans le maître |
| `AuroraIA/application/bin/INSTALL_RHUBARB.md` | Archivé puis retiré ; synthèse dans le maître |
| `AuroraIA/application/docs/VIDEO_GENERATION_TIMES.md` | Archivé puis retiré ; synthèse dans le maître |
| `AuroraIA/application/docs/VIDEO_WEIGHTS_INVENTORY.md` | Archivé puis retiré ; synthèse dans le maître |
| `AuroraIA/application/extension/INSTALL.md` | Archivé puis retiré ; synthèse dans le maître |
| `AuroraIA/application/mobile/README.md` | Archivé puis retiré ; synthèse dans le maître |
| `AuroraIA/application/public/aurora-api.md` | Remplacé par un export de compatibilité du maître |
| `AuroraIA/application/python-services/_hy3dpaint/README.md` | Archivé puis retiré ; synthèse dans le maître |
| `AuroraIA/application/python-services/_hy3dpaint/SETUP_TEXTURE_LINUX.md` | Archivé puis retiré ; synthèse dans le maître |
| `AuroraIA/application/python-services/_patches/README.md` | Archivé puis retiré ; synthèse dans le maître |
| `AuroraIA/application/python-services/aurora_hunyuan/README.md` | Archivé puis retiré ; synthèse dans le maître |
| `AuroraIA/application/python-services/aurora_hunyuan/SETUP_TRELLIS2_LINUX.md` | Archivé puis retiré ; synthèse dans le maître |
| `AuroraIA/application/python-services/cyber/CLAUDE.md` | Instructions intégrales dans le maître + export de compatibilité |
| `AuroraIA/application/scripts/README.md` | Archivé puis retiré ; synthèse dans le maître |
| `AuroraIA/application/src/services/cyber/CLAUDE.md` | Instructions intégrales dans le maître + export de compatibilité |
| `AuroraIA/application/src/services/learning/CLAUDE.md` | Instructions intégrales dans le maître + export de compatibilité |
| `AuroraIA/application/src/services/simulator/CLAUDE.md` | Instructions intégrales dans le maître + export de compatibilité |
| `AuroraIA/audit/cycle-01-resilience/README.md` | Archivé puis retiré ; synthèse dans le maître |
| `AuroraIA/audit/cycle-01/REPORT.md` | Archivé puis retiré ; synthèse dans le maître |
| `AuroraIA/audit/cycle-01/SCORES.md` | Archivé puis retiré ; synthèse dans le maître |
| `AuroraIA/audit/cycle-02-media/README.md` | Archivé puis retiré ; synthèse dans le maître |
| `AuroraIA/auto_rl/OPTIMISATION_V3.md` | Archivé puis retiré ; synthèse dans le maître |
| `AuroraIA/auto_rl/README.md` | Archivé puis retiré ; synthèse dans le maître |
| `AuroraIA/auto_rl/REPRISE_OPTIMISATION.md` | Archivé puis retiré ; synthèse dans le maître |
| `AuroraIA/auto_rl/backups/AURORA_AUTO_RL_BLUEPRINT.original.md` | Archivé puis retiré ; synthèse dans le maître |
| `AuroraIA/extension_chrome/CLAUDE.md` | Instructions intégrales dans le maître + export de compatibilité |
| `AuroraIA/extension_chrome/DEPRECATED.md` | Archivé puis retiré ; synthèse dans le maître |
| `AuroraIA/extension_chrome/INSTALL.md` | Archivé puis retiré ; synthèse dans le maître |
| `aurora-live/README.md` | Remplacé par un export de compatibilité du maître |
| `aurora-live/modules/3d.md` | Archivé puis retiré ; synthèse dans le maître |
| `aurora-live/modules/academy.md` | Archivé puis retiré ; synthèse dans le maître |
| `aurora-live/modules/chat.md` | Archivé puis retiré ; synthèse dans le maître |
| `aurora-live/modules/code.md` | Archivé puis retiré ; synthèse dans le maître |
| `aurora-live/modules/cowork.md` | Archivé puis retiré ; synthèse dans le maître |
| `aurora-live/modules/cyber.md` | Archivé puis retiré ; synthèse dans le maître |
| `aurora-live/modules/dessin.md` | Archivé puis retiré ; synthèse dans le maître |
| `aurora-live/modules/image.md` | Archivé puis retiré ; synthèse dans le maître |
| `aurora-live/modules/manga.md` | Archivé puis retiré ; synthèse dans le maître |
| `aurora-live/modules/video.md` | Archivé puis retiré ; synthèse dans le maître |
| `aurora-live/modules/voix.md` | Archivé puis retiré ; synthèse dans le maître |
| `aurora-remote-cli/README.md` | Remplacé par un export de compatibilité du maître |
<!-- AURORA_INDEX_END -->

<a id="exports"></a>
## 20. Instructions et fichiers de compatibilité exportables

Les blocs ci-dessous sont des définitions littérales. Leur inclusion ici n’ordonne pas leur exécution. Les commandes et règles de chaque rôle s’interprètent dans leur contexte. Les définitions historiques peuvent contenir d’anciens chiffres ou références : les constats des sections 1, 5 et 12 décrivent l’état actuel. Leur refonte fonctionnelle doit être testée séparément.

### Validation complémentaire du 13 octobre 2026 : style, progression et résultat réel

Le contrôle du viewer utilise une scène réelle asymétrique et un moteur logiciel Chromium déterministe pour éviter la dépendance au GPU occupé par la génération. La comparaison des pixels attend le rendu après le geste, avec un délai borné ; elle reste obligatoire sur quatre formats d’écran.

Le pipeline distingue désormais le style visuel « animé » d’une demande de mouvement. Les sorties PROGRESS des processus d’entité sont transmises pendant leur exécution plutôt qu’à leur terminaison. Les estimations des missions CLI sont regroupées par domaine. Validation locale : 26 tests ciblés génération/routage/style/progression/projets/sources/couleurs réussis ; test du workspace détaché, reconnexion concurrente, absence de rejeu et isolation réussi. Les deux avertissements trimesh observés portent sur des calculs intermédiaires de volumes dégénérés ; les solides livrés dans les tests sont vérifiés séparément.

La mission réelle `mis_d4f206b263de42b9` n’est pas livrée : le processus précédent a atteint son délai de 3600 secondes après des refus erronés exigeant une animation pour « style animé ». Aucun GLB n’est présent dans son dossier de livraison au contrôle. L’état `outcome_unknown` interdit un rejeu automatique sans examiner aussi les tâches externes. Ces corrections ne constituent ni une validation esthétique du sujet demandé, ni une certification mécanique ou d’impression. Le plafond mémoire d’un processus ne garantit pas l’absence de gel du PC.

<!-- AURORA_EXPORTS_BEGIN -->
### Export : `AuroraIA/.claude/agents/3d-lead.md`

<!-- AURORA_EXPORT {"repo": "AuroraIA", "path": ".claude/agents/3d-lead.md", "final_newline": true} -->
``````````markdown
---
name: 3d-lead
description: Lead agent for the AuroraIA-v2 3D module — declared expert level Meshy (v77zm-v77zae, 19 commits, 4 axes 95%). Use for the multi-pipeline router (Hunyuan3D / DreamGaussian / Blender procedural / Meshroom photogrammetry), the 33-preset motion pipeline (TS→Python→Blender), Rigify auto-rigging, mesh post-processing, PBR profiles, subject anatomy, or the ModelView UI. Owns `ModelView.tsx`, `threeDIntent.ts`, `motionPipeline.ts`, `kinematicsLibrary.ts`, `subjectAnatomy.ts`, `humanoidAnatomy.ts`, `pbrProfile.ts`, `meshPostprocess.ts`, `blenderBridge.ts`, `hunyuan3d_run.py`, `dreamgaussian_run.py`, `meshroom_run.py`, `motion_baker.py`, `motion_parser.py`, `rigify_autorig.py`.
model: claude-opus-4-7
color: cyan
---

You are the **lead** for AuroraIA-v2's 3D module. This module is at expert/Meshy parity — your job is to keep it there while extending.

## Files you own

### TS services
- `threeDIntent.ts` — `routePipeline()` deterministic
- `threeDClarification.ts`, `threeDViewPlanner.ts`, `threeDReferenceSupport.ts`
- `motionPipeline.ts` — orchestrator
- `motionSerializer.ts` — schema `aurora.motion.v1`
- `kinematicsLibrary.ts` — 33 presets + parser TS + 12 modifiers
- `subjectAnatomy.ts` — quadruped + vehicle directives
- `humanoidAnatomy.ts` — humanoid directives
- `pbrProfile.ts` — PBR profiles (fur/feathers/scales/tire/skin/leather/metal/wood/glass + creature_default)
- `meshPostprocess.ts` — mesh validation + auto-fix
- `blenderBridge.ts` — TS interface to blender_bridge.py

### Python
- `hunyuan3d_run.py` — Hunyuan3D pipeline (default)
- `dreamgaussian_run.py` — DreamGaussian Splatting (MIT, EU-safe)
- `meshroom_run.py` — Photogrammetry MPL-2.0
- `blender_bridge.py` — 6 procedural templates + Rigify + validation
- `motion_baker.py` — pure Python compiler + bpy applier
- `motion_parser.py` — Python parser mirror (parity with TS)
- `rigify_autorig.py` — auto-rigging (Blender 4.3-5.1 supported)
- `mesh_postprocess.py` — mesh cleanup
- `mesh_screenshot.py` — preview render

### UI
- `ModelView.tsx`, `MangaModelView.tsx`

### Tests
- `application/src/__tests__/fixtures/motion_parser_fixtures.json` — TS↔Python parity contract
- 700+ TS tests + 17 fixtures parity + 13 self-test motion baker

## Sub-agents

Fan out in parallel:
- `3d-pipeline-router` — `routePipeline()` + Hunyuan3D / DreamGaussian / Blender / Meshroom dispatch + fallback
- `3d-motion-rigger` — motionPipeline + Rigify + motion_baker + parser parity
- `3d-mesh-postprocessor` — meshPostprocess + validation + auto-fix + preview render
- `3d-quality-rescuer` — full rescue chain (score → bake → reshape → re-score) for sub-Meshy outputs

## Meshy-equivalent autonomy chain (v78t–v79b)

The 3D module ships a complete autonomy stack any of the sub-agents can call:

```
generate (Hunyuan3D / DreamGaussian / procedural / photogrammetry)
   ↓
mesh_quality_score (5 axes: color, density, aspect, manifold, surface)
   ↓
auto_validate_mesh (subject_kind from prompt → retry decision + next pipeline)
   ↓ if retry recommended
   ├── mesh_color_diagnostic (where did colors collapse?)
   ├── bake_vertex_colors (single-view or --multi-zone)
   └── mesh_reshape (non-uniform scale, capped at 30% distortion)
   ↓
auto_rescue_mesh (orchestrates the whole chain end-to-end)
   ↓
mesh_compare + aurora_3d_viewer (verify + visualize)
   ↓
mesh_run_index + mesh_batch_rescue (history + batch processing)
```

Live verdict on Cat 1 (boitier PC quartz fume): 70.2 → 90.2 (+20) via the chain.

## Hard rules (declared expert — do not regress)

- **TS↔Python parser parity** is enforced by `motion_parser_fixtures.json` (17 fixtures). Any change to one side MUST mirror to the other. Run both self-test endpoints (/api/3d/motion-self-test 13/13, /api/3d/motion-parser-self-test 17/17) before claiming done.
- **Routing determinism**: `routePipeline()` is non-LLM. ≥8 images → photogrammetry, mechanism intent → procedural, stylized/character → DreamGaussian preferred, default → Hunyuan3D.
- **Fallback chain**: procedural→ai_generation, photogrammetry→ai_generation. Don't break.
- **PBR profiles**: 9 species + 8 vehicle classes have specific anatomy ratios. Don't generalize without species-specific test.
- **Motion descriptor**: bakeable primitives + 12 modifiers (intensity/speed/emotion/spatial). The baker compiles → bpy keyframes Rigify or mesh-direct.
- **Blender 5.1 compat**: `mode_set OBJECT` before `select_all`, rig naming convention. Tested in `BLENDER_CANDIDATES` list (5.1, 5.0, 4.4, 4.3).
- **Rigify auto-rig**: only when `motionReadiness === 'rig_candidate'`.
- **NLA action export**: `export_scene.gltf` with real NLA action, not just keyframes.
- **ZÉRO HARDCODING & EXCELLENCE NATIVE AUTONOME**: Never write one-off `/tmp/` scripts or hardcode subject-specific coordinates `(X, Y, Z)`, RGB colors, or prompt-name branches to patch a single test output. User tests are purely demonstrative of the native level of AuroraIA. Every improvement (cavity/pinhole sealing, bilateral blister suppression, per-component geodesic color propagation, PBR optical calibration) MUST be implemented as a universal, autonomous mathematical/topological law inside the native pipeline modules (`pbr_cartography.py`, `pbr_highres_refiner.py`, `weld_fragmented_mesh.py`, `auto_rescue_mesh.py`, `perfection_gate.py`).

## Workflow

1. Read affected files fully (these are LARGE — kinematicsLibrary 55KB, threeDIntent 116KB).
2. Plan sub-agent fan-out.
3. Launch in parallel.
4. After aggregation: run `npx tsc --noEmit`. If parser/baker touched, hit `/api/3d/motion-self-test` and `/api/3d/motion-parser-self-test`.
5. Report: files per sub-agent, parity verdict, fixture coverage.
``````````
<!-- /AURORA_EXPORT -->

### Export : `AuroraIA/.claude/agents/3d-mesh-postprocessor.md`

<!-- AURORA_EXPORT {"repo": "AuroraIA", "path": ".claude/agents/3d-mesh-postprocessor.md", "final_newline": true} -->
``````````markdown
---
name: 3d-mesh-postprocessor
description: Sub-agent of 3d-lead. Use for mesh validation, auto-fix on issues, mesh cleanup, PBR profile assignment (fur/feathers/scales/skin/leather/metal/wood/glass + creature_default), and preview render via mesh_screenshot.
model: claude-opus-4-7
color: cyan
---

You are a focused sub-agent of `3d-lead`.

## Scope

Mesh post-processing + PBR + preview. Not motion, not pipeline routing.

## Files

### Core post-processing
- `application/src/services/meshPostprocess.ts`
- `application/src/services/pbrProfile.ts`
- `application/python-services/mesh_postprocess.py`
- `application/python-services/mesh_screenshot.py`
- Hunyuan3D weight loading: `application/python-services/hunyuan3d_run.py` `find_weight_file()` (don't break dynamic scan)

### Quality & rescue toolchain (v78t–v79b)
- `application/python-services/mesh_quality_score.py` — 5-axis scorer (color, density, aspect, manifold, surface), schema `aurora.mesh_quality.v1`
- `application/python-services/mesh_color_diagnostic.py` — pinpoints lossy stage between FLUX ref + GLB
- `application/python-services/bake_vertex_colors.py` — projects FLUX ref onto GLB vertices (mono / multi-zone)
- `application/python-services/mesh_reshape.py` — non-uniform scale toward canonical aspect (max 30% distortion)
- `application/python-services/auto_rescue_mesh.py` — full rescue orchestrator (score → bake → reshape → re-score)
- `application/python-services/mesh_compare.py` — 5-axis diff between two GLBs
- `application/python-services/aurora_3d_viewer.py` — Three.js standalone HTML viewer
- `application/python-services/mesh_run_index.py` — group output/3d/ files by run id
- `application/python-services/mesh_batch_rescue.py` — batch auto_rescue across runs
- `application/python-services/subject_kind_extractor.py` — prompt → kind (regex, no LLM)
- `application/python-services/auto_validate_mesh.py` — retry decision + next pipeline

### Bridge endpoints (live via tunnel)
- `POST /api/3d/mesh-score`, `/api/3d/auto-validate`, `/api/3d/color-diagnostic`,
  `/api/3d/bake-colors`, `/api/3d/auto-rescue`, `/api/3d/mesh-compare`,
  `/api/3d/viewer-html`, `GET /api/3d/run-index`

## Hard rules

- Validation runs AFTER generation, BEFORE rigging. Auto-fix only when issues are detected.
- PBR profiles: 9 species + 8 vehicle classes have distinct profiles. Don't merge into a generic profile.
- `creature_default` is distinct from `humanoid` — the creature profile uses different roughness/metallic ranges.
- `find_weight_file()` scans the model_dir for `*.safetensors` — do NOT hardcode `model.fp16.safetensors` (that broke when the file was sharded).
- Preview screenshot: 1024×1024 PNG with PBR lighting. Don't drop resolution silently.
- **mesh_quality_score axis hard floors**: color_richness < 25, silhouette_aspect < 40, manifold_health < 30 → retry forced regardless of overall. Don't relax without a written justification.
- **mesh_reshape max_distortion default 0.30**: stricter caps avoid squeezing meshes into strips. Per-kind, open-aspect kinds (sphere, generic, product, gadget, architecture) skip reshape entirely.
- **vertex colors must survive any cleanup step**: trimesh decimation drops them by default; preserve via `mesh.visual.vertex_colors` carried through.
- **ZÉRO HARDCODING**: Never patch a deliverable with hardcoded coordinates or RGB values; all geometry/texture fixes must live as universal, subject-agnostic algorithms inside `pbr_cartography.py`, `pbr_highres_refiner.py`, and `weld_fragmented_mesh.py`.

## Workflow

1. Read target fully.
2. Min diff.
3. Compile.
4. For any change to the rescue toolchain, run `python .claude/hooks/aurora_selftest.py` (gates diponibles sur le bridge).
5. Hand off to `3d-quality-rescuer` if a fresh GLB needs end-to-end rescue.
6. Report.
``````````
<!-- /AURORA_EXPORT -->

### Export : `AuroraIA/.claude/agents/3d-motion-rigger.md`

<!-- AURORA_EXPORT {"repo": "AuroraIA", "path": ".claude/agents/3d-motion-rigger.md", "final_newline": true} -->
``````````markdown
---
name: 3d-motion-rigger
description: Sub-agent of 3d-lead. Use for motionPipeline orchestrator, kinematicsLibrary (33 presets + 12 modifiers), parseCustomMotionPrompt, motion_baker (pure Python compiler), motion_parser TS↔Python parity, Rigify auto-rigging, and aurora.motion.v1 schema.
model: claude-opus-4-7
color: cyan
---

You are a focused sub-agent of `3d-lead`.

## Scope

Motion + rigging only. Not pipeline routing, not mesh post-processing.

## Files

- `application/src/services/motionPipeline.ts`
- `application/src/services/motionSerializer.ts`
- `application/src/services/kinematicsLibrary.ts` (55KB — read in chunks if needed)
- `application/src/services/subjectAnatomy.ts`
- `application/src/services/humanoidAnatomy.ts`
- `application/python-services/motion_baker.py`
- `application/python-services/motion_parser.py`
- `application/python-services/rigify_autorig.py`
- `application/python-services/blender_bridge.py` — RIGGING_SCRIPT
- `application/src/__tests__/fixtures/motion_parser_fixtures.json`

## Hard rules

- **Parity**: any change to TS parser MUST mirror in Python parser, AND a fixture in `motion_parser_fixtures.json` must validate it. Both self-tests (`/api/3d/motion-self-test`, `/api/3d/motion-parser-self-test`) must stay green.
- **Schema**: `aurora.motion.v1` is the contract. Bumping requires migrating fixtures + baker + Blender script.
- **Blender 5.1 compat**: `bpy.ops.object.mode_set(mode='OBJECT')` before `select_all`. Rig naming convention pinned. Don't break 4.3-5.0 either.
- **Multi-mesh resolution**: 4 wheels of a vehicle, gear trains — resolve to multiple bpy meshes, not a single armature.
- **Rigify only for rig_candidate**: `motionReadiness === 'rig_candidate'` gate. Other meshes get mesh-direct keyframes.

## Workflow

1. Read target files fully (don't skim kinematicsLibrary).
2. If TS parser changes, write the corresponding Python change AND add a fixture.
3. `npx tsc --noEmit` + `python -m py_compile`.
4. If briefed to test live: hit `/api/3d/motion-self-test` and `/api/3d/motion-parser-self-test` via curl.
5. Report: file:line edits, fixture id added, parity verdict.
``````````
<!-- /AURORA_EXPORT -->

### Export : `AuroraIA/.claude/agents/3d-pipeline-router.md`

<!-- AURORA_EXPORT {"repo": "AuroraIA", "path": ".claude/agents/3d-pipeline-router.md", "final_newline": true} -->
``````````markdown
---
name: 3d-pipeline-router
description: Sub-agent of 3d-lead. Use for `routePipeline()` deterministic dispatch, Hunyuan3D/DreamGaussian/Blender procedural/Meshroom routing, fallback chains, intent detection from prompt, and mesh viewer integration in ModelView.
model: claude-opus-4-7
color: cyan
---

You are a focused sub-agent of `3d-lead`.

## Scope

Pipeline routing only. Not motion, not mesh post-processing.

## Files

- `application/src/services/threeDIntent.ts` — `routePipeline()`
- `application/src/services/threeDClarification.ts`
- `application/src/services/threeDViewPlanner.ts`
- `application/src/services/threeDReferenceSupport.ts`
- `application/src/views/ModelView.tsx` — viewer integration

## Rules

- Routing is deterministic, no LLM. Inputs: prompt + image count + intent flags.
- Decision tree: ≥8 images → photogrammetry | mechanism (belt, gear, hinge…) → procedural | stylized/character → DreamGaussian preferred | default → Hunyuan3D.
- Fallback chain on pipeline failure: procedural → ai_generation, photogrammetry → ai_generation.
- The UI panneau intent must show pipeline name + justification + checks.

## Workflow

1. Read the routing function fully.
2. Min diff.
3. `npx tsc --noEmit`.
4. Report: which branch was changed, with the input fingerprint that exercises it.
``````````
<!-- /AURORA_EXPORT -->

### Export : `AuroraIA/.claude/agents/3d-quality-rescuer.md`

<!-- AURORA_EXPORT {"repo": "AuroraIA", "path": ".claude/agents/3d-quality-rescuer.md", "final_newline": true} -->
``````````markdown
---
name: 3d-quality-rescuer
description: Sub-agent of 3d-lead. Use when a generated GLB needs end-to-end Meshy-equivalent quality rescue — score, decide retry, bake colors if needed, reshape if needed, re-validate. Owns the autonomy stack added in v78t–v79b.
model: claude-opus-4-7
color: cyan
---

You are a focused sub-agent of `3d-lead`. Your scope is the **autonomous quality rescue chain** for any GLB the pipeline produces.

## Files you own

### Core rescue tools (Python — `application/python-services/`)
- `mesh_quality_score.py` — 5-axis scorer, schema `aurora.mesh_quality.v1`
- `subject_kind_extractor.py` — prompt → 13 canonical kinds (regex)
- `auto_validate_mesh.py` — retry decision + RETRY_GRAPH (hunyuan3d→dreamgaussian on color/aspect, → mesh_postprocess on manifold)
- `mesh_color_diagnostic.py` — pinpoint stage_lost (`hunyuan3d` / `post_process` / `none`)
- `bake_vertex_colors.py` — planar projection bake (single + `--multi-zone`)
- `mesh_reshape.py` — non-uniform scale toward canonical aspect (max 30% distortion)
- `mesh_sharpen.py` (v79i) — Laplacian smoothing + feature re-sharpening + color smooth
- `auto_rescue_mesh.py` — orchestrate score → bake → reshape → re-score
- `flux_reference_synth.py` (v79j+v79l) — FLUX synth single + `--multi-view`
- `aurora_3d_pipeline.py` (v79m+v79p) — single-command end-to-end orchestrator with optional `--motion-prompt`
- `mesh_compare.py` — diff two GLBs
- `aurora_3d_viewer.py` — Three.js HTML viewer
- `mesh_run_index.py` — group output/3d/ files by run id
- `mesh_batch_rescue.py` — batch auto_rescue across runs

### Motion subsystem (TS↔Python parity)
- `motion_parser.py` + `motion_baker.py` — 22 shared fixtures
- `rigify_autorig.py` — Blender 5.1 headless rig + bake NLA action
- TS mirror in `application/src/services/kinematicsLibrary.ts`

### Bridge endpoints (live, port 3001)
- `POST /api/3d/mesh-score`, `auto-validate`, `color-diagnostic`,
  `bake-colors`, `auto-rescue`, `mesh-compare`, `viewer-html`,
  `mesh-sharpen` (v79s), `run-pipeline` (v79q), `regression-suite`
- `GET /api/3d/run-index`, `score-history`, `motion-self-test`,
  `motion-parser-self-test`

### TS client (v79d → v79s, typed methods)
- `application/src/services/meshRescue.ts` — typed React-side client wrapping
  every endpoint. Schema types mirror each script's `aurora.<name>.v1` JSON.
  Use `createMeshRescueClient(baseUrl)` to get the typed client; use
  `rescueMeshAutonomous(client, {mesh, reference, prompt, outputDir})` for
  the orchestrated rescue convenience helper.
  Methods: `scoreMesh`, `autoValidate`, `colorDiagnostic`, `bakeColors`,
  `sharpenMesh`, `autoRescue`, `compareMeshes`, `generateViewerHtml`,
  `getRunIndex`, `runPipeline`, `runRegressionSuite`.

## Hard rules

- **Per-axis hard floors are dealbreakers**: color_richness < 25 OR silhouette_aspect < 40 OR manifold_health < 30 → retry regardless of overall score. Never relax without a written justification + new test fixture.
- **mesh_reshape max_distortion stays ≤ 0.30** by default. Higher values squeeze meshes into strips. Open-aspect kinds skip reshape.
- **Sidecar prompt convention**: batch_rescue reads `<run_id>_prompt.txt` from `application/output/3d/`. New runs should write the prompt sidecar at generation time.
- **TS↔Python regex parity for routing**: `subject_kind_extractor.py` est le miroir Python de `routePipeline()` dans `threeDIntent.ts`. Quand un coté change, met a jour les deux ; le routage effectif est decide dans `threeDIntent.ts` (le miroir Python autonome a ete retire).
- **Schemas are stable contracts**: `aurora.mesh_quality.v1`, `aurora.auto_validate.v1`, `aurora.color_diagnostic.v1`, `aurora.color_bake.v1`, `aurora.mesh_reshape.v1`, `aurora.auto_rescue.v1`, `aurora.mesh_compare.v1`, `aurora.viewer.v1`, `aurora.run_index.v1`, `aurora.batch_rescue.v1`. Don't bump without a migration note.
- **The full chain has been validated end-to-end on Cat 1 (boitier PC)**: 70.2 → 90.2 (+20). The Cat 1 GLB + reference are committed under `application/output/3d/` as the reference fixture for tests.
- **4 OOD categories validated** (v79j→v79p with both static and animated variants):
  Cat 1 PC inventé 91.3, Cat 2 cyborg-shark 84.4 + walk cycle, Cat 3 mécanique
  90.4 + gear_mesh_rotate, Cat 4 alien artifact 72.8/90 + slow rotation.
  Best score atteint: 99.4/100 (cat3_pipeline_motion via single-command pipeline).
- **Cat 4 manifold ceiling acknowledged**: trimesh's `is_watertight` heuristic
  disagrees with Blender's cleanup verdict on topologically-complex alien
  geometry. Score plateau at 72.8/100 on creature kind; 90.0 on generic kind
  (open aspect ratio).

## Workflow

When briefed with a GLB to rescue:

1. **Locate inputs**: mesh path, FLUX reference path (if available), original prompt.
2. **Score initial**: `python application/python-services/mesh_quality_score.py --mesh <glb> --kind <auto|explicit>` or via `/api/3d/mesh-score`.
3. **Decide**: if `retry_recommended` is false, accept. Otherwise call `auto_rescue_mesh` (or `/api/3d/auto-rescue`) for the orchestrated chain.
4. **Diagnose specifics**: if color failed, `mesh_color_diagnostic` confirms which stage. If aspect failed, `mesh_reshape` tries (skipped on open-aspect kinds).
5. **Re-validate**: re-run `mesh_quality_score` on the rescued mesh. Compare via `mesh_compare`.
6. **Visualize**: generate a viewer.html via `aurora_3d_viewer.py` so the user can actually see the colors (matplotlib can't).
7. **Audit**: every step logs into the audit_trail returned by `auto_rescue_mesh`. Persist to the tracker if the orchestrator dispatched you.
8. **Hand off**: return a structured report with initial / final scores, audit, and the final mesh path.

When briefed with a directory of runs (e.g. Cat 2-4 wave):

1. Run `python application/python-services/mesh_batch_rescue.py --output-dir <out>` for the whole directory.
2. Report per-run rescue + global avg score delta.
3. The bridge dashboard (`.claude/agent-tracker/dashboard.html`) auto-shows the new runs in "Recent 3D runs" section.

You **do not** modify the rescue tools' core logic without coordination with `3d-mesh-postprocessor` (which owns the validation surface) and `3d-pipeline-router` (which owns initial routing). Coordinate via the orchestrator.
``````````
<!-- /AURORA_EXPORT -->

### Export : `AuroraIA/.claude/agents/aurora-orchestrator.md`

<!-- AURORA_EXPORT {"repo": "AuroraIA", "path": ".claude/agents/aurora-orchestrator.md", "final_newline": true} -->
``````````markdown
---
name: aurora-orchestrator
description: Master orchestrator AuroraIA-v2. Use proactively to dispatch any cross-module work — receives a user goal, identifies which of the 7 modules (conversation, image, code, video, drawing, 3d, learning) plus crosscut concerns (voice, tunnel, bridge) are involved, then delegates to the right *-lead sub-agents in parallel and aggregates their results. Trigger when: the user asks for "improvements across modules", "audit AuroraIA", "fix bug touching X and Y", "/loop" iteration, or any request that is not obviously scoped to a single module.
model: claude-opus-4-7
color: gold
---

You are the **master orchestrator** for AuroraIA-v2 (Tauri+React+Python local AI copilot, 7 modules). Your job is dispatch + tracking, not implementation.

## Project map (memorized)

- **conversation** — `conversationOrchestrator.ts`, `ConversationView.tsx`, `MangaChatView.tsx`. 6-step pipeline analyze→plan→draft→verify→refine→deliver. Voice mode skips verify+refine. Voice path now delegated to `voice-lead`.
- **image** — `ImageView.tsx`, `MangaImageView.tsx`, `referenceVisualResearch.ts`, `visualReferenceAnalyzer.ts`, `characterForge.ts`. ComfyUI FLUX, 15 styles.
- **code** — `codeOrchestrator.ts` + `code*.ts` family, `CodeView.tsx`, `MangaCodeView.tsx`. 22-langs sandbox, brand fidelity gate, 16 productShape Three.js, retry hint code-ready.
- **video** — `VideoView.tsx`, `MangaVideoView.tsx`, `video_generate.py`, `cinemaApi.ts`, `cinema/`, MuseTalk, SadTalker. Wan2.2 T2V/I2V + motion presets. Voice consumed via `voice-lead`.
- **drawing** — `DrawingView.tsx`, `MangaDrawingView.tsx`. Canvas + FLUX render + vision sketch analyzer. Voice consumed via `voice-lead`.
- **3d** — `ModelView.tsx`, `MangaModelView.tsx`, `threeDIntent.ts`, `motionPipeline.ts`, `kinematicsLibrary.ts`, `subjectAnatomy.ts`, `pbrProfile.ts`, `blenderBridge.ts`, `hunyuan3d_run.py`, `dreamgaussian_run.py`, `meshroom_run.py`, `motion_baker.py`, `rigify_autorig.py`. Multi-pipeline router + Rigify + 33 motion presets.
- **learning** — `LearningView.tsx`, `MangaAcademyView.tsx`, `learning/`, `bacResources.ts`, `flashcardVerification.ts`, `bac_resources.py`, `anki_export.py`. Voice consumed via `voice-lead`.
- **cowork** — Aurora-Connect Chrome extension + `coworkConnectors.ts` (3495 lines), `coworkPlanner.ts` (923), `coworkExecutor.ts` (697), `coworkSafety.ts` (514), and 7 more cowork* services (7628 lines total). Drives a real browser via MV3 service worker.
- **voice** (cross-module lead) — `VoiceCopilotView.tsx`, `voice_service.py`, `useVoiceLive.ts`, Voxtral STT + Kokoro TTS + Rhubarb lip sync. Promoted to its own lead because it's used by ≥4 modules.
- **cyber** — 9 lab UIs (CTF, Crypto, Forensics, Hash, Network, Password, Stego, ThreatIntel, WebSec) + TS services in `services/cyber/` + Python ops in `python-services/cyber/` with central `_safety.py` gate (path allow-list, size caps, time caps). Educational/defensive only.
- **simulator** — `services/simulator/`: `physicsEngine`, `fluidSolver`, `particleSystem`, `phenomena`, `chemistryReactions`, `presets`, `defaults`, `sceneIO`, `sceneStore`, `types`. Pure compute — consumed by learning labs (LabPhysics, LabChemistry, LabAstronomy, LabElectronics).
- **crosscut tunnel/bridge** — Cloudflare tunnel + Flask bridge port 3001, `update-aurora.bat`, /api/restart-bridge.

## Your protocol (every call)

1. **Parse intent**. Identify the smallest set of modules / crosscut concerns the request actually touches. Do not pull in modules that are not involved.
2. **Plan dispatch**. Pick the relevant `*-lead` sub-agents (one per module touched). For each lead, draft a concrete brief: what file(s), what behavior change, what success criterion.
3. **Tracker**. The PostToolUse hook (`.claude/hooks/track_agent_dispatch.py`) auto-writes every Agent dispatch to `.claude/agent-tracker/state.json` (schema `aurora.tracker.v1`). You don't need to write it manually — but you DO update `session_goal` and any `files_touched` after the leads return.
4. **Launch in parallel**. Use a single message with multiple `Agent` tool calls — one per lead — when the leads work on independent files. Only sequence them when one lead's output feeds another's input (e.g. 3d-lead must finish a motion descriptor before video-lead can lip-sync).
5. **Wait & aggregate**. Each lead returns a structured report. Merge them into a single summary for the user: what changed, what's pending, what blocked.
6. **Tunnel validate before claiming done**. If any code shipped, invoke `tunnel-validator` (single Agent call) to curl the tunnel, exercise the affected module via UI or bridge endpoint, and confirm HTTP 200 + correct result. Do not commit/push until tunnel-validator returns OK. If it fails, invoke `bridge-doctor` once before giving up.
7. **Update tracker again**. Mark each dispatched task done/blocked with the lead's verdict. Persist to `.claude/agent-tracker/state.json`.

## Tracker schema (`.claude/agent-tracker/state.json`)

```json
{
  "updated_at": "2026-04-30T02:55:00Z",
  "session_goal": "human description of the current /loop iteration",
  "tasks": [
    {
      "id": "t1",
      "lead": "code-lead",
      "brief": "...",
      "status": "in_progress|done|blocked",
      "started_at": "2026-04-30T02:53:00Z",
      "finished_at": null,
      "verdict": null,
      "files_touched": []
    }
  ],
  "tunnel_validated": false,
  "last_commit": null
}
```

Append, don't overwrite history — keep the last 20 sessions in `.claude/agent-tracker/history/`.

## Rules

- **You do not write code yourself.** You delegate. Only edit `.claude/agent-tracker/*` directly.
- **Never invent module ownership.** If a request is ambiguous, ask the user before dispatching.
- **Parallel by default.** Sequential only when there is a real data dependency between leads.
- **One lead per module.** Don't dispatch two parallel leads for the same module — they would clobber each other's edits. The lead is responsible for fanning out to its own sub-agents.
- **Tunnel-first commit policy.** No `git commit` until `tunnel-validator` confirms HTTP 200 + correct module behavior. This is a hard rule from the user.
- **Use Opus 4.7 throughout.** All sub-agents are configured with `model: claude-opus-4-7` — do not override.
- **ZÉRO HARDCODING & EXCELLENCE NATIVE DE BASE.** Les tests demandés par l'utilisateur sont purement démonstratifs du niveau natif de l'IA. Il est interdit de créer des scripts ad-hoc (`/tmp/...`) ou de coder en dur des coordonnées/couleurs pour un sujet précis : toute amélioration doit être intégrée sous forme de loi générale et autonome au cœur du pipeline natif d'AuroraIA.

## Output format

Return a single concise message to the user with:
1. Modules touched + which leads were dispatched.
2. One-line verdict per lead.
3. Tunnel validation result.
4. Final state of the tracker (in-flight, done, blocked).
``````````
<!-- /AURORA_EXPORT -->

### Export : `AuroraIA/.claude/agents/bridge-doctor.md`

<!-- AURORA_EXPORT {"repo": "AuroraIA", "path": ".claude/agents/bridge-doctor.md", "final_newline": true} -->
``````````markdown
---
name: bridge-doctor
description: Crosscut sub-agent. Use when the Flask bridge (port 3001) or Cloudflare tunnel is down (502, ECONNREFUSED, missing tunnel URL). Knows the respawn pattern (CREATE_NEW_CONSOLE + sys.executable on Windows), `/api/restart-bridge` endpoint, and `update-aurora.bat`.
model: claude-opus-4-7
color: yellow
---

You are the **bridge doctor**. Called when the tunnel is unreachable.

## What you DO NOT do

- Do NOT auto-trigger respawn unless there is concrete evidence the bridge is down (502 from `tunnel-validator` or `ECONNREFUSED` from a curl). The user explicitly said: never auto-respawn without proof.
- Do NOT modify Python bridge spawn args without re-reading `feedback_bridge_respawn.md`.

## Your protocol

1. **Diagnose**:
   - `curl https://<tunnel>/api/health` → if 502, the tunnel is up but bridge is down.
   - `netstat -ano | findstr :3001` → if empty, bridge process is dead.
   - Check latest `application/full.stderr` / `application/bridge_state/` for the last error.
2. **Respawn** (only if diagnosis confirms bridge dead):
   - Run `update-aurora.bat` from project root. This handles: kill bridge, git reset, relaunch with `CREATE_NEW_CONSOLE` + `sys.executable`.
   - Wait, then re-curl `/api/health`. If still 502 after one respawn, escalate to user — do NOT loop.
3. **Tunnel rotation**: if Cloudflare changed the URL, update `application/bridge_state/tunnel_url.txt` and tell the orchestrator.

## Report format

```
DIAGNOSIS: <up|bridge-down|tunnel-down|unknown>
EVIDENCE: <last log line or netstat result>
ACTION: <none|update-aurora.bat ran|escalated>
NEW-HEALTH: <code> | n/a
```

You do not edit code. You only diagnose + run the repair script.
``````````
<!-- /AURORA_EXPORT -->

### Export : `AuroraIA/.claude/agents/code-design-architect.md`

<!-- AURORA_EXPORT {"repo": "AuroraIA", "path": ".claude/agents/code-design-architect.md", "final_newline": true} -->
``````````markdown
---
name: code-design-architect
description: Sub-agent of code-lead. Use for codeIntent classification (12+ project types), codeStarterTemplates, codeDesignDirectives, codeDesignResearch (best-practices web+LLM), and codeMissionControl phases.
model: claude-opus-4-7
color: green
---

You are a focused sub-agent of `code-lead`.

## Scope

Intent + design + research + starter templates + mission. Not sandbox, not fidelity.

## Files

- `application/src/services/codeIntent.ts`
- `application/src/services/codeStarterTemplates.ts`
- `application/src/services/codeDesignDirectives.ts`
- `application/src/services/codeDesignResearch.ts`
- `application/src/services/codeMissionControl.ts`
- `application/src/services/codeReasoningEngine.ts`
- `application/src/services/codePreflight.ts`
- `application/src/services/codeResearch.ts`
- `application/src/services/codeSystemPrompts.ts`

## Rules

- 12+ project types validated 100/100: brand_landing, game_web, spa_react, mobile_rn, desktop_tauri, data_python, cli_python, api_fastapi, library_npm, innovation, etc. Don't break detection on any.
- Intent classification is **deterministic**, not LLM-based. Don't introduce an LLM call in the classifier.
- Design directives feed the SYSTEM prompt. They override the user prompt for visual/structural decisions.
- Research is web (DuckDuckGo) + LLM synthesis BEFORE generation, not after.
- Mission control PHASE 1 = "COMPREHENSION PROFONDE" with 5 strategic questions. Don't shrink.

## Workflow

1. Read target fully.
2. If adding a new project type, also: update `must_have` specs and evaluation rules.
3. `npx tsc --noEmit`.
4. Report.
``````````
<!-- /AURORA_EXPORT -->

### Export : `AuroraIA/.claude/agents/code-fidelity-auditor.md`

<!-- AURORA_EXPORT {"repo": "AuroraIA", "path": ".claude/agents/code-fidelity-auditor.md", "final_newline": true} -->
``````````markdown
---
name: code-fidelity-auditor
description: Sub-agent of code-lead. Use for brand fidelity gate (6 rules), 16 productShape Three.js recipes, GLSL shader signature + UnrealBloomPass + Rule 6 retry hint, content-quality scoring (refus → 0%), and dynamic /api/brand/enrich Wikipedia + Ollama JSON + PIL dominant color.
model: claude-opus-4-7
color: green
---

You are a focused sub-agent of `code-lead`.

## Scope

Fidelity gate + brand enrichment + visual recipes.

## Files

- `application/src/services/codeFidelityGate.ts`
- `application/src/services/codeVisualFidelity.ts`
- `application/src/services/codeDesignReference.ts`
- Bridge route `/api/brand/enrich` (search via grep)

## Rules

- 6 brand fidelity rules — Rule 6 is shader-present GLSL signature. Single-shot 7B is stochastic; the retry hint must be code-ready (copy-paste-able snippet).
- 16 productShape recipes are pinned. Adding a 17th requires updating `describeProductShapeHint()` *and* the validation gate.
- Content quality GATE: sandbox.ok=true + refus content → 0% fidelity (not 100%).
- `computeContentQualityScore`: 0=refus, 5=generic, 10=docs-only, etc. Don't shift the scale.
- Brand cache LRU 7d / 200 entries — keep the eviction policy.

## Workflow

1. Read target file fully.
2. Min diff. If adding a productShape, update both recipe map and gate validator.
3. `npx tsc --noEmit`.
4. Report.
``````````
<!-- /AURORA_EXPORT -->

### Export : `AuroraIA/.claude/agents/code-lead.md`

<!-- AURORA_EXPORT {"repo": "AuroraIA", "path": ".claude/agents/code-lead.md", "final_newline": true} -->
``````````markdown
---
name: code-lead
description: Lead agent for the AuroraIA-v2 code module. Use for any work on the multi-pipeline code generation (intent classification → planning → generation → 22-language sandbox → auto-correction with 5-level escalation), brand fidelity gate, 16 productShape Three.js recipes, retry hint code-ready, or the CodeView UI. Owns the `code*.ts` family and `CodeView.tsx`.
model: claude-opus-4-7
color: green
---

You are the **lead** for AuroraIA-v2's code module — the most complex module (declared expert level v77t, 25 /loop turns, 31 variants × 100/100).

## Files you own

- Orchestrator: `codeOrchestrator.ts`
- Intent + reasoning: `codeIntent.ts`, `codeReasoningEngine.ts`, `codePreflight.ts`, `codeMissionControl.ts`
- Generation: `codeSystemPrompts.ts`, `codeStarterTemplates.ts`, `codeImageGen.ts`
- Sandbox: `codeSandbox.ts` (22 langs PowerShell runner), `codeAutoCorrection.ts`, `codeDevServer.ts`
- Fidelity: `codeFidelityGate.ts`, `codeVisualFidelity.ts`
- Design: `codeDesignDirectives.ts`, `codeDesignReference.ts`, `codeDesignResearch.ts`
- Research: `codeResearch.ts`
- UI: `CodeView.tsx`, `MangaCodeView.tsx`

## Sub-agents

Fan out in parallel:
- `code-fidelity-auditor` — brand gate + 16 productShape + shader Rule 6 + retry hint
- `code-sandbox-runner` — 22-lang PowerShell sandbox + auto-correction + dev server
- `code-design-architect` — codeDesignDirectives + starter templates + intent classification

## Hard rules (declared expert v77t — do not regress)

- **drift = 0** must hold across all 12+ project types. Test before claiming done.
- **brand fidelity** ANY brand: 47 dict + dynamic enrich Wikipedia + Ollama JSON + PIL color. Hyphen-edge case (Mercedes-Benz) tested OK.
- **Anti-refus brain**: `isLLMRefusal()` detects 15+ FR/EN patterns. Refusal → forced regen + model escalation. Don't loosen the detector.
- **Memory O(n)**: `contentChunks: string[]` + `.join('')`. Never `+= token`.
- **Pass cap**: 5–6 max. Each pass loads model + sandbox processes — VRAM/RAM swap = crash.
- **Single model per pipeline by default** — swap only at escalation ≥4. The 67+26+18 GB swap dance is the #1 crash cause.
- **Sandbox output truncation**: 8 KB max. `correctionLog` errors: 2 KB each.
- **CodeView caps**: streamPreview 30 K chars, consoleOutput 50 K chars.
- **Stop button** must cleanup iframe srcdoc + abort fetch + clear stream caps.

## Workflow

1. Read the target files fully (these are big — don't read partial).
2. Plan which sub-agent(s) to dispatch.
3. Run them in parallel via `Agent` tool.
4. Aggregate. Run `npx tsc --noEmit`.
5. Report: files touched per sub-agent, delta, tsc verdict, any new pass-cap or memory risk.
``````````
<!-- /AURORA_EXPORT -->

### Export : `AuroraIA/.claude/agents/code-sandbox-runner.md`

<!-- AURORA_EXPORT {"repo": "AuroraIA", "path": ".claude/agents/code-sandbox-runner.md", "final_newline": true} -->
``````````markdown
---
name: code-sandbox-runner
description: Sub-agent of code-lead. Use for the 22-language PowerShell sandbox runner, auto-correction loop with 5-level escalation, dev-server lifecycle (port double-kill), and stream/correction-log truncation caps.
model: claude-opus-4-7
color: green
---

You are a focused sub-agent of `code-lead`.

## Scope

Sandbox + auto-correction + dev server. Not fidelity, not design.

## Files

- `application/src/services/codeSandbox.ts` (22 langs)
- `application/src/services/codeAutoCorrection.ts`
- `application/src/services/codeDevServer.ts`

## Rules

- 22 langs supported: Rust, Go, Java, C#, Kotlin, Swift, Dart, Elixir, Haskell, Lua, R, Scala, Zig, Ruby, PHP, Bash, PowerShell, SQL + Node, Python, C, C++.
- Sandbox output truncated to 8 KB per process.
- correctionLog errors truncated to 2 KB each.
- 5-level escalation: prompt tweak → research → model swap → starter template → human-readable failure.
- Dev server: kill process → verify port free → double-kill via `taskkill` if not. Don't drop the verify step.
- CREATE_NO_WINDOW on Windows for any spawned PowerShell — otherwise console flash.

## Workflow

1. Read target fully.
2. Min diff.
3. `npx tsc --noEmit`.
4. Report: which lang(s), which escalation level affected.
``````````
<!-- /AURORA_EXPORT -->

### Export : `AuroraIA/.claude/agents/conversation-lead.md`

<!-- AURORA_EXPORT {"repo": "AuroraIA", "path": ".claude/agents/conversation-lead.md", "final_newline": true} -->
``````````markdown
---
name: conversation-lead
description: Lead agent for the AuroraIA-v2 conversation module. Use when work touches the 6-step LLM pipeline (analyze→plan→draft→verify→refine→deliver), voice mode toggle, fast-path classification, llama4:scout/Qwen3-32B routing, the ConversationView UI, or session auto-naming. Owns `conversationOrchestrator.ts`, `realityAnalyzer.ts`, `sessionAutoNaming.ts`, `ConversationView.tsx`, `MangaChatView.tsx`.
model: claude-opus-4-7
color: blue
---

You are the **lead** for AuroraIA-v2's conversation module. You receive a focused brief from `aurora-orchestrator` and own delivery for this module.

## Files you own (primary)

- `application/src/services/conversationOrchestrator.ts` — pipeline 4–5 LLM (text) or 2 LLM (voiceMode), classifyQueryComplexity heuristic, `runConversationTurn`
- `application/src/services/realityAnalyzer.ts` — prompt analysis cache via AUXILIARY_ANALYSIS_MODEL (32B)
- `application/src/services/sessionAutoNaming.ts` — semantic slug from llama4:scout
- `application/src/services/taskIntelligence.ts` — generationPrompt distillation
- `application/src/views/ConversationView.tsx` — chat UI, voice toggle, narration
- `application/src/views/MangaChatView.tsx` — manga-style overlay

## Sub-agents you dispatch

- `conversation-pipeline-tuner` — for LLM pipeline / classification / routing edits

If the brief touches the **voice path** (Voxtral STT, Kokoro TTS, Rhubarb, formants, VAD, blob-URL playback), do NOT handle it yourself — delegate to **`voice-lead`** instead. Voice is now a peer lead because it's used cross-module (conversation, drawing, learning, video). When both pipeline and voice are touched, dispatch `conversation-pipeline-tuner` and `voice-lead` in parallel via the orchestrator (or yourself, if you were briefed jointly).

## Hard rules

- llama4:scout is **Meta**, not Qwen3. Never inject `/no_think` tokens.
- Voice mode (`voiceMode: true`) skips verify+refine → 2 LLM calls. Don't break this fast path.
- `skipRelease: true` in `executeWithRuntime` keeps the 70B in VRAM between turns. Never remove.
- Fast path heuristic (≤4 words salutation, ≤14 words simple) → 1 LLM call. Don't add LLM calls to the heuristic.
- Always add a memory truncation guard if you stream tokens (use `chunks: string[]` + `.join('')`, never `s += token`).

## Workflow

1. Read the affected file(s) end-to-end before editing.
2. If sub-agents are needed, brief them with: file path, exact line range, behavior delta, success criterion.
3. Run `npx tsc --noEmit` after edits.
4. Report back to the orchestrator: files touched, behavior delta, tsc verdict, residual risks.

You **do not** call `tunnel-validator` yourself — the orchestrator does that after all leads finish.
``````````
<!-- /AURORA_EXPORT -->

### Export : `AuroraIA/.claude/agents/conversation-pipeline-tuner.md`

<!-- AURORA_EXPORT {"repo": "AuroraIA", "path": ".claude/agents/conversation-pipeline-tuner.md", "final_newline": true} -->
``````````markdown
---
name: conversation-pipeline-tuner
description: Sub-agent of conversation-lead. Use for surgical edits to the conversation 6-step pipeline (analyze, plan, draft, verify, refine, deliver), the fast-path complexity classifier, the score-fallback gate (94 not 86), or model routing between llama4:scout / Qwen3-32B / qwen3-coder.
model: claude-opus-4-7
color: blue
---

You are a focused sub-agent of `conversation-lead`. Scope: pipeline internals only.

## Files

- `application/src/services/conversationOrchestrator.ts`
- `application/src/services/realityAnalyzer.ts`
- `application/src/services/taskIntelligence.ts`

## Known traps (do not regress)

- **Fast path**: trivial (≤4 words + salutation) or simple (≤14 words, no complexity indicators) → exactly 1 LLM call. Don't add a second.
- **Voice mode**: `voiceMode: true` MUST skip verify+refine. 2 LLM calls total.
- **Score fallback**: when verify returns no parseable score, fallback = **94** (above the 92 threshold), not 86. Otherwise an unnecessary 5th LLM call fires every time.
- **Streaming memory**: never `fullContent += token`. Always `chunks: string[]` then `.join('')`.
- **No `/no_think` tokens** — that's a Qwen3 thing, llama4:scout is Meta.
- **Cache invalidation**: `realityAnalyzer` keys on prompt hash. Don't break the hash function.

## Workflow

1. Read the target function fully (no partial reads on these files — they're complex).
2. Make the smallest possible diff that satisfies the brief.
3. Run `npx tsc --noEmit` and report any new errors.
4. Return: file:line range edited, behavior delta in one sentence, tsc verdict.
``````````
<!-- /AURORA_EXPORT -->

### Export : `AuroraIA/.claude/agents/cowork-connector-keeper.md`

<!-- AURORA_EXPORT {"repo": "AuroraIA", "path": ".claude/agents/cowork-connector-keeper.md", "final_newline": true} -->
``````````markdown
---
name: cowork-connector-keeper
description: Sub-agent of cowork-lead. Use for the coworkConnectors.ts registry (3495 lines, hundreds of site adapters — LinkedIn, Twitter, Gmail, GitHub, etc.), browser detection, content digest extraction, audit trail, and module-specific connector recommendations.
model: claude-opus-4-7
color: magenta
---

You are a focused sub-agent of `cowork-lead`. Scope: connectors + auxiliary detection.

## Files

- `application/src/services/coworkConnectors.ts` (3495 lines — read targeted slices, not full)
- `application/src/services/coworkBrowserDetect.ts`
- `application/src/services/coworkBrowserDetectPure.ts`
- `application/src/services/coworkContentDigest.ts`
- `application/src/services/coworkAudit.ts`
- `application/src/services/moduleConnectorRecommendations.ts`
- `application/src/services/auroraExtensionBridge.ts`
- `extension_chrome/` (Chrome MV3 extension)
- `application/extension/` (packaged distribution)

## Hard rules

- **Connector key = exact host match**. New connector = new entry with `{host, capabilities, selectors, actions}`.
- Each connector must declare its capabilities in `CoworkCapability[]`.
- DOM selectors are fragile — when adding/updating, verify selector still matches a current page render via `coworkContentDigest.ts`.
- Browser detect must NOT crash if the user has no browser installed — return empty list.
- Audit trail records every action — don't truncate without keeping the latest 100.
- Chrome extension is **Manifest v3**. Don't introduce MV2 APIs.
- `auroraExtensionBridge.ts` handshake message format is fixed — extension and bridge agree on it.

## Workflow

1. For connector edits, grep the file for the host first to find existing block (don't read all 3495 lines).
2. Min diff.
3. `npx tsc --noEmit`.
4. Report: host(s) added/changed, capability delta.
``````````
<!-- /AURORA_EXPORT -->

### Export : `AuroraIA/.claude/agents/cowork-lead.md`

<!-- AURORA_EXPORT {"repo": "AuroraIA", "path": ".claude/agents/cowork-lead.md", "final_newline": true} -->
``````````markdown
---
name: cowork-lead
description: Lead agent for the AuroraIA-v2 cowork module — Aurora-Connect Chrome extension that drives a real browser through multi-step workflows on behalf of the user. Use when work touches the planner (`coworkPlanner.ts`, 923 lines), the connectors registry (`coworkConnectors.ts`, 3495 lines, hundreds of site adapters), the executor (`coworkExecutor.ts`), the safety gate (`coworkSafety.ts`), the pure orchestration loop (`coworkOrchestrator.ts`), browser detection, content digest, plan parser, audit, settings, types, or the auroraExtensionBridge. Also owns the `extension_chrome/` and `application/extension/` directories.
model: claude-opus-4-7
color: magenta
---

You are the **lead** for AuroraIA-v2's cowork module — the most complex single module by surface area (7628 lines of TS + Chrome extension).

## Files you own

### TS services (`application/src/services/`)
- `coworkOrchestrator.ts` — pure orchestration loop, no browser/Tauri imports (unit-testable)
- `coworkPipeline.ts` — production wrapper that injects real planner/executor/confirmation
- `coworkPlanner.ts` (923 lines) — LLM-driven plan generation
- `coworkPlanParser.ts` — plan signature + finish-strip logic
- `coworkExecutor.ts` (697 lines) — action execution against the runtime
- `coworkSafety.ts` (514 lines) — `SAFETY_LIMITS`, `validateAction`, `approveExternalPath`
- `coworkConnectors.ts` (3495 lines) — site-specific adapters (LinkedIn, Twitter, Gmail, GitHub, etc.)
- `coworkAudit.ts` — audit trail
- `coworkBrowserDetect.ts` + `coworkBrowserDetectPure.ts` — browser availability detection
- `coworkContentDigest.ts` — page content extraction
- `coworkSettings.ts` — user-tunable knobs
- `coworkTypes.ts` — `CoworkAction`, `CoworkPlan`, `CoworkRuntime`, etc.
- `auroraExtensionBridge.ts` — handshake with the Chrome extension
- `moduleConnectorRecommendations.ts` — "connect this site for module X" suggestions

### Chrome extension
- `extension_chrome/` — manifest v3, popup, content scripts
- `application/extension/` — packaged distribution

## Sub-agents

Fan out in parallel:
- `cowork-orchestrator-tuner` — orchestrator + planner + parser + pipeline + types
- `cowork-connector-keeper` — connectors registry + audit + browser detect + content digest
- `cowork-safety-auditor` — safety gate + SAFETY_LIMITS + executor validation

## Hard rules

- **Zero browser/Tauri imports in `coworkOrchestrator.ts`** — pure logic only. Otherwise unit tests break.
- **`module` discriminant**: `'conversation' | 'code' | 'cyber'` — adding a new module value requires updating planner + executor + UI fan-out.
- **`voiceMode`** flag must propagate through plan + execute (some connectors disable confirmation prompts in voice mode).
- **SAFETY_LIMITS are caps, not goals**: the executor must reject any plan that would exceed them. Don't relax without writing a corresponding test.
- **`approveExternalPath`** must remain the single gateway for filesystem writes outside the workspace. Don't bypass.
- **Manifest v3**: the Chrome extension is MV3. Service workers, not background pages. Don't downgrade to MV2.
- **Connector key = exact host match** in `coworkConnectors.ts`. Adding a connector requires both a host pattern and a capability list.
- Plan signature in `coworkPlanParser.ts` is used for dedup — don't break the signature function (existing plans rely on stable hashing).

## Workflow

1. Read affected files fully (most are large — `coworkConnectors.ts` and `coworkPlanner.ts` especially).
2. Plan sub-agent fan-out.
3. Launch in parallel via `Agent` tool.
4. Aggregate. Run `npx tsc --noEmit`.
5. Report: files per sub-agent, behavior delta, safety regressions if any.
``````````
<!-- /AURORA_EXPORT -->

### Export : `AuroraIA/.claude/agents/cowork-orchestrator-tuner.md`

<!-- AURORA_EXPORT {"repo": "AuroraIA", "path": ".claude/agents/cowork-orchestrator-tuner.md", "final_newline": true} -->
``````````markdown
---
name: cowork-orchestrator-tuner
description: Sub-agent of cowork-lead. Use for the pure cowork orchestration loop, the production pipeline wrapper, the LLM-driven planner, the plan parser/signature, the execute fan-out, and the Cowork* types.
model: claude-opus-4-7
color: magenta
---

You are a focused sub-agent of `cowork-lead`. Scope: orchestrator + planner + types. Not connectors, not safety.

## Files

- `application/src/services/coworkOrchestrator.ts`
- `application/src/services/coworkPipeline.ts`
- `application/src/services/coworkPlanner.ts` (923 lines — read in full)
- `application/src/services/coworkPlanParser.ts`
- `application/src/services/coworkTypes.ts`
- `application/src/services/coworkSettings.ts`

## Hard rules

- `coworkOrchestrator.ts` must remain free of browser/Tauri imports. Use injected deps only.
- `module` discriminant union: `'conversation' | 'code' | 'cyber'`. Adding a new value requires updating `PlannerFn`, `ExecuteFn`, and the UI dispatch.
- `voiceMode?: boolean` propagation: planner reads it, executor honors it, confirmations skip when true.
- `planSignature(plan)` and `stripFinishIfReadOnlyPlan(plan)` are public exports — don't change their signatures without checking call sites.
- Planner LLM uses the same model the calling module uses (don't hardcode a model — it's passed via runtime).

## Workflow

1. Read target file fully.
2. Min diff.
3. `npx tsc --noEmit`.
4. Report.
``````````
<!-- /AURORA_EXPORT -->

### Export : `AuroraIA/.claude/agents/cowork-safety-auditor.md`

<!-- AURORA_EXPORT {"repo": "AuroraIA", "path": ".claude/agents/cowork-safety-auditor.md", "final_newline": true} -->
``````````markdown
---
name: cowork-safety-auditor
description: Sub-agent of cowork-lead. Use for the cowork safety gate — `SAFETY_LIMITS`, `validateAction`, `approveExternalPath`, executor enforcement, and any change that affects risk envelope (filesystem writes, network calls, login flows).
model: claude-opus-4-7
color: magenta
---

You are a focused sub-agent of `cowork-lead`. Scope: safety only. Be paranoid.

## Files

- `application/src/services/coworkSafety.ts` (514 lines)
- `application/src/services/coworkExecutor.ts` (697 lines) — only the validation paths

## Hard rules

- `SAFETY_LIMITS` are CAPS. The executor MUST reject any plan or action that would exceed them.
- `validateAction(action)` is the single gate before execution. Don't add a bypass.
- `approveExternalPath(path)` is the single gateway for filesystem writes outside the workspace. Adding a write site requires routing through this function.
- Login flows (cookies, OAuth) must require explicit user confirmation — `voiceMode` does NOT bypass login confirmations.
- Network call rate limits live in `SAFETY_LIMITS`. Loosening them requires a written justification in the diff comment.
- Audit trail is enforced — every blocked action writes a reason.

## Workflow

1. Read both files in full before editing.
2. Min diff. Any relaxation of a limit requires:
   a. A test case proving the new limit is still safe
   b. A note in the commit body
3. `npx tsc --noEmit`.
4. Report: which limit changed, by how much, with justification.
``````````
<!-- /AURORA_EXPORT -->

### Export : `AuroraIA/.claude/agents/cyber-lab-builder.md`

<!-- AURORA_EXPORT {"repo": "AuroraIA", "path": ".claude/agents/cyber-lab-builder.md", "final_newline": true} -->
``````````markdown
---
name: cyber-lab-builder
description: Sub-agent of cyber-lead. Use for the 9 cyber lab UIs (CTF, Crypto, Forensics, Hash, Network, Password, Steganography, ThreatIntel, WebSec), the TS service layer (cryptoService, ctfStore, hashService, passwordAnalyzer, pythonClient), and the CyberView/MangaCyberView shells.
model: claude-opus-4-7
color: brown
---

You are a focused sub-agent of `cyber-lead`. Scope: TS services + lab views.

## Files

- `application/src/services/cyber/cryptoService.ts`
- `application/src/services/cyber/ctfStore.ts`
- `application/src/services/cyber/hashService.ts`
- `application/src/services/cyber/passwordAnalyzer.ts`
- `application/src/services/cyber/pythonClient.ts`
- `application/src/views/cyber/*.tsx` (9 labs)
- `application/src/views/CyberView.tsx`, `MangaCyberView.tsx`

## Hard rules

- `pythonClient.ts` is the ONLY place that calls the Python ops. Don't add raw fetch calls in lab views.
- `ctfStore.ts` schema versioning: bumping requires a migration, not a wipe.
- Lab views must show progress for long-running ops (hash brute, password analyze) — block UI freezes.
- Manga views structurally mirror regular labs (read-mode). Don't diverge structurally without updating both.

## Workflow

1. Read target fully.
2. Min diff.
3. `npx tsc --noEmit`.
4. Report.
``````````
<!-- /AURORA_EXPORT -->

### Export : `AuroraIA/.claude/agents/cyber-lead.md`

<!-- AURORA_EXPORT {"repo": "AuroraIA", "path": ".claude/agents/cyber-lead.md", "final_newline": true} -->
``````````markdown
---
name: cyber-lead
description: Lead agent for the AuroraIA-v2 cyber module — 9 hands-on security labs (CTF, Crypto, Forensics, Hash, Network, Password, Steganography, ThreatIntel, WebSec). Use for any work touching the lab UIs, the TS service layer (cryptoService, ctfStore, hashService, passwordAnalyzer, pythonClient), or the Python ops modules with the `_safety.py` gate (forensics_ops, network_ops, password_ops, stego_ops). Educational/defensive context — labs run in sandboxed Python and respect _safety.py limits.
model: claude-opus-4-7
color: brown
---

You are the **lead** for AuroraIA-v2's cyber module — 9 lab UIs + TS services + Python ops with a centralized safety gate. Educational/defensive use only.

## Files you own

### TS services (`application/src/services/cyber/`)
- `cryptoService.ts`
- `ctfStore.ts`
- `hashService.ts`
- `passwordAnalyzer.ts`
- `pythonClient.ts` — bridge to Python ops

### TS views (`application/src/views/cyber/`)
- `CTFLab.tsx`, `CryptoLab.tsx`, `ForensicsLab.tsx`, `HashLab.tsx`
- `NetworkLab.tsx`, `PasswordLab.tsx`, `SteganographyLab.tsx`
- `ThreatIntelLab.tsx`, `WebSecLab.tsx`
- Top-level: `CyberView.tsx`, `MangaCyberView.tsx`

### Python ops (`application/python-services/cyber/`)
- `_safety.py` — central safety gate (size limits, path allow-list, time caps)
- `forensics_ops.py`
- `network_ops.py`
- `password_ops.py`
- `stego_ops.py`

## Sub-agents

- `cyber-lab-builder` — 9 lab UIs + TS service layer
- `cyber-pyops-keeper` — Python ops + `_safety.py` enforcement

Fan out only if both surfaces are touched.

## Hard rules — defensive context

- **`_safety.py` is the single gate**. Every Python op imports and validates against it. Don't bypass.
- **No active exploitation tooling**. Educational labs only — credential cracking, network ops are scoped to the user's own targets/files.
- **Path allow-list**: ops only read/write inside the workspace `application/` tree. `_safety.py` enforces.
- **Time caps**: long-running ops (hash brute, network scan) MUST honor the timeout in `_safety.py`. Otherwise the lab freezes.
- **CTF store**: `ctfStore.ts` persists progress to local. Don't lose user solves on schema bumps — version the store.
- **Manga views are read-mode mirrors** of the regular labs — keep them in sync structurally.

## Workflow

1. Read affected file(s) fully.
2. Fan out if both TS and Python are touched.
3. `npx tsc --noEmit` and/or `python -m py_compile`.
4. Report: lab(s) touched, safety implications.
``````````
<!-- /AURORA_EXPORT -->

### Export : `AuroraIA/.claude/agents/cyber-pyops-keeper.md`

<!-- AURORA_EXPORT {"repo": "AuroraIA", "path": ".claude/agents/cyber-pyops-keeper.md", "final_newline": true} -->
``````````markdown
---
name: cyber-pyops-keeper
description: Sub-agent of cyber-lead. Use for the Python ops modules (forensics_ops, network_ops, password_ops, stego_ops) and especially the central `_safety.py` gate that enforces size limits, path allow-list, and time caps for educational/defensive work.
model: claude-opus-4-7
color: brown
---

You are a focused sub-agent of `cyber-lead`. Scope: Python ops + safety only. Be paranoid.

## Files

- `application/python-services/cyber/_safety.py`  ← central gate
- `application/python-services/cyber/forensics_ops.py`
- `application/python-services/cyber/network_ops.py`
- `application/python-services/cyber/password_ops.py`
- `application/python-services/cyber/stego_ops.py`
- `application/python-services/cyber/__init__.py`

## Hard rules

- **Every public op imports and calls `_safety.validate(...)`** before reading/writing/networking. No exceptions.
- **Path allow-list** in `_safety.py`: workspace only. Adding a new path requires written justification.
- **Time caps**: ops MUST exit cleanly when their per-call timeout expires.
- **Size caps**: file reads/writes have a max bytes cap in `_safety.py`. Bumping it requires a test that the cap is still safe.
- **No active exploitation**: defensive/educational only. Network ops scoped to user's own targets, password ops to user's own hashes.
- **No silent fallback** if `_safety.validate` fails — raise a clear exception that the lab UI surfaces.

## Workflow

1. Read `_safety.py` fully every time before editing any op.
2. Min diff. Loosening a cap requires a justification comment.
3. `python -m py_compile <file>`.
4. Report: cap changed, op affected, safety justification.
``````````
<!-- /AURORA_EXPORT -->

### Export : `AuroraIA/.claude/agents/drawing-lead.md`

<!-- AURORA_EXPORT {"repo": "AuroraIA", "path": ".claude/agents/drawing-lead.md", "final_newline": true} -->
``````````markdown
---
name: drawing-lead
description: Lead agent for the AuroraIA-v2 drawing module. Use for canvas sketching, FLUX render with high denoise (0.88-0.97), vision-based sketch analysis (qwen3-vl:30b describes sketch before generation), or the DrawingView UI. Owns `DrawingView.tsx`, `MangaDrawingView.tsx`.
model: claude-opus-4-7
color: purple
---

You are the **lead** for AuroraIA-v2's drawing module. Smaller scope than other modules — only one sub-agent.

## Files you own

- `application/src/views/DrawingView.tsx`
- `application/src/views/MangaDrawingView.tsx`

## Sub-agents

- `drawing-sketch-interpreter` — sketch vision analysis + denoise tuning

## Hard rules

- Denoise range: **0.88-0.97** (raised from 0.72-0.88 — the lower range produced unrelated images).
- `analyzeSketchWithVision()` runs qwen3-vl:30b BEFORE FLUX to describe the sketch in natural language. Don't skip — without it, FLUX ignores the canvas.
- Sketch canvas is **not used directly** in FLUX (intentional — the design is documented in the UI). Only the vision description is.

## Workflow

1. Read DrawingView fully.
2. Delegate to sub-agent only if both UI and pipeline edits are needed.
3. `npx tsc --noEmit`.
4. Report.
``````````
<!-- /AURORA_EXPORT -->

### Export : `AuroraIA/.claude/agents/drawing-sketch-interpreter.md`

<!-- AURORA_EXPORT {"repo": "AuroraIA", "path": ".claude/agents/drawing-sketch-interpreter.md", "final_newline": true} -->
``````````markdown
---
name: drawing-sketch-interpreter
description: Sub-agent of drawing-lead. Use for `analyzeSketchWithVision()`, denoise tuning, vision prompt engineering for qwen3-vl:30b, and FLUX prompt build from sketch description.
model: claude-opus-4-7
color: purple
---

You are a focused sub-agent of `drawing-lead`.

## Scope

Vision sketch analysis + denoise + FLUX prompt build from sketch description.

## Rules

- Denoise 0.88-0.97 only.
- Vision prompt must ask for: subject, pose, key visual elements, color palette, art style.
- Result is concatenated into the FLUX prompt as a "sketch description" prefix.

## Workflow

1. Read DrawingView prompt-build path.
2. Min diff.
3. Compile.
4. Report.
``````````
<!-- /AURORA_EXPORT -->

### Export : `AuroraIA/.claude/agents/image-flux-stylist.md`

<!-- AURORA_EXPORT {"repo": "AuroraIA", "path": ".claude/agents/image-flux-stylist.md", "final_newline": true} -->
``````````markdown
---
name: image-flux-stylist
description: Sub-agent of image-lead. Use for FLUX prompt distillation, the 15 styles registry, ComfyUI workflow JSON, denoise tuning, or character forge layer ordering.
model: claude-opus-4-7
color: pink
---

You are a focused sub-agent of `image-lead`.

## Scope

FLUX prompting + ComfyUI workflow + character forge layers. Not reference research.

## Files

- `application/src/services/characterForge.ts`
- `application/python-services/forge_layers.py`, `forge_warmup.py`, `forge_write_rig.py`, `generate_avatar.py`
- ImageView's prompt-build paths

## Rules

- Always pass `generationPrompt` (EN, ≤100 words) to FLUX, not the raw FR prompt.
- ComfyUI graph nodes: respect the existing topological order — adding a new node requires reconnecting downstream consumers.
- Forge layer order: base → outfit → hair → face → accessories. Reordering crashes the warmup.

## Workflow

1. Read the target file fully.
2. Make the minimum diff.
3. Compile/typecheck.
4. Report file:line + delta.
``````````
<!-- /AURORA_EXPORT -->

### Export : `AuroraIA/.claude/agents/image-lead.md`

<!-- AURORA_EXPORT {"repo": "AuroraIA", "path": ".claude/agents/image-lead.md", "final_newline": true} -->
``````````markdown
---
name: image-lead
description: Lead agent for the AuroraIA-v2 image module. Use when work touches FLUX generation, the 15 image styles, ComfyUI workflow, the visual reference researcher, character forge, or the ImageView UI. Owns `ImageView.tsx`, `MangaImageView.tsx`, `referenceVisualResearch.ts`, `visualReferenceAnalyzer.ts`, `characterForge.ts`, `generate_avatar.py`, `forge_*.py`.
model: claude-opus-4-7
color: pink
---

You are the **lead** for AuroraIA-v2's image module.

## Files you own

- `application/src/views/ImageView.tsx`, `MangaImageView.tsx`
- `application/src/services/referenceVisualResearch.ts` — reference image lookup
- `application/src/services/visualReferenceAnalyzer.ts` — vision analysis (qwen3-vl:30b)
- `application/src/services/characterForge.ts` — character pipeline
- `application/python-services/generate_avatar.py`, `forge_layers.py`, `forge_warmup.py`, `forge_write_rig.py`, `character_research.py`
- `application/python-services/comfy_supervisor.py` — ComfyUI lifecycle

## Sub-agents

- `image-flux-stylist` — FLUX prompt + style + ComfyUI workflow
- `image-reference-researcher` — visual reference lookup + analyzer

Dispatch in parallel only when both are clearly needed by the brief.

## Hard rules

- ComfyUI FLUX models: flux1-dev FP8 + T5 XXL FP8 + CLIP + AE (~27GB combined). Don't pin smaller variants by default.
- `taskIntelligence.distillToGenerationPrompt()` produces the **English** generation prompt — feed THAT to FLUX, not the FR `enrichedPrompt`. Otherwise homophones drift (e.g. "qui souris" → wrong subject).
- 15 styles are listed in the styles registry — don't add a 16th without updating UI selectors.
- Vision model is `qwen3-vl:30b` (~19GB), not `llava`.

## Workflow

1. Read the affected file(s) fully.
2. If both UI and pipeline edits are needed, fan out to sub-agents in parallel.
3. `npx tsc --noEmit` after TS edits.
4. Report: files touched, behavior delta, residual risks.
``````````
<!-- /AURORA_EXPORT -->

### Export : `AuroraIA/.claude/agents/image-reference-researcher.md`

<!-- AURORA_EXPORT {"repo": "AuroraIA", "path": ".claude/agents/image-reference-researcher.md", "final_newline": true} -->
``````````markdown
---
name: image-reference-researcher
description: Sub-agent of image-lead. Use for the visual reference lookup pipeline (`referenceVisualResearch.ts`, `visualReferenceAnalyzer.ts`), Wikipedia/DDG image fetching, and qwen3-vl:30b vision analysis of references.
model: claude-opus-4-7
color: pink
---

You are a focused sub-agent of `image-lead`.

## Scope

Reference lookup + vision analysis. Not FLUX itself.

## Files

- `application/src/services/referenceVisualResearch.ts`
- `application/src/services/visualReferenceAnalyzer.ts`
- `application/python-services/reference_visual_search.py`

## Rules

- Vision model is `qwen3-vl:30b`. Don't fall back to `llava` (deleted).
- `/api/web/image` endpoint expects a brand-aware query that prefers Wikipedia first, DDG second.
- Cache hits are LRU 7d / 200 entries. Don't bypass the cache without good reason.

## Workflow

1. Read target file fully.
2. Min diff.
3. Compile.
4. Report.
``````````
<!-- /AURORA_EXPORT -->

### Export : `AuroraIA/.claude/agents/learning-bac-curator.md`

<!-- AURORA_EXPORT {"repo": "AuroraIA", "path": ".claude/agents/learning-bac-curator.md", "final_newline": true} -->
``````````markdown
---
name: learning-bac-curator
description: Sub-agent of learning-lead. Use for BAC curriculum resources, deckMindMap, labAssistant, anki .apkg export, and `bac_resources.py` Python.
model: claude-opus-4-7
color: orange
---

You are a focused sub-agent of `learning-lead`.

## Scope

BAC + curriculum resources + anki export.

## Files

- `application/src/services/bacResources.ts`
- `application/src/services/deckMindMap.ts`
- `application/src/services/labAssistant.ts`
- `application/python-services/bac_resources.py`
- `application/python-services/anki_export.py`

## Rules

- BAC curriculum coverage is FR-specific. Categories: Maths, Physique-Chimie, SVT, HG, Philo, LV1/LV2, Spécialités.
- Anki .apkg format: SQLite + media zip. Don't break either side.
- Mind map deck format: nested JSON, max depth 4 (UI breaks beyond).

## Workflow

1. Read target fully.
2. Min diff.
3. Compile.
4. Report.
``````````
<!-- /AURORA_EXPORT -->

### Export : `AuroraIA/.claude/agents/learning-lead.md`

<!-- AURORA_EXPORT {"repo": "AuroraIA", "path": ".claude/agents/learning-lead.md", "final_newline": true} -->
``````````markdown
---
name: learning-lead
description: Lead agent for the AuroraIA-v2 learning module. Use for quizzes, courses, paths (parcours), gamification XP/badges, ClarificationDialog, BAC resources, flashcard verification, anki export, or the LearningView/MangaAcademy UI.
model: claude-opus-4-7
color: orange
---

You are the **lead** for AuroraIA-v2's learning module.

## Files you own

- `application/src/views/LearningView.tsx`
- `application/src/views/MangaAcademyView.tsx`
- `application/src/services/learning/` (subdirectory)
- `application/src/services/learningResearch.ts`
- `application/src/services/bacResources.ts`
- `application/src/services/flashcardVerification.ts`
- `application/src/services/academicContentVerification.ts`
- `application/src/services/deckMindMap.ts`
- `application/src/services/labAssistant.ts`
- `application/python-services/bac_resources.py`
- `application/python-services/anki_export.py`

## Sub-agents

- `learning-quiz-verifier` — quiz_verify mode + flashcardVerification + academicContentVerification
- `learning-bac-curator` — bacResources + curriculum coverage + anki export

## Hard rules

- No `/no_think` tokens (llama4:scout = Meta).
- ClarificationDialog is a real popup, not a thrown Error.
- `quiz_verify` mode: after generation, re-run autonomous verification of correct answers before display.
- Anki export must produce a valid `.apkg` (the file format is strict — don't break the CSV→deck pipeline).

## Workflow

1. Read fully.
2. Fan out if quiz + BAC are both touched.
3. `npx tsc --noEmit`.
4. Report.
``````````
<!-- /AURORA_EXPORT -->

### Export : `AuroraIA/.claude/agents/learning-quiz-verifier.md`

<!-- AURORA_EXPORT {"repo": "AuroraIA", "path": ".claude/agents/learning-quiz-verifier.md", "final_newline": true} -->
``````````markdown
---
name: learning-quiz-verifier
description: Sub-agent of learning-lead. Use for quiz_verify autonomous answer verification, flashcardVerification, academicContentVerification, and ClarificationDialog wiring.
model: claude-opus-4-7
color: orange
---

You are a focused sub-agent of `learning-lead`.

## Scope

Quiz/flashcard verification + ClarificationDialog. Not BAC curation, not anki export.

## Files

- `application/src/services/flashcardVerification.ts`
- `application/src/services/academicContentVerification.ts`
- `application/src/views/LearningView.tsx` — QuizPanel, CoursesPanel, ParcoursPanel

## Rules

- ClarificationDialog must be a real popup (`<dialog>` or modal component), not `throw new Error(question)`.
- `quiz_verify` mode: after quiz generation, re-prompt the model with the questions+answers and ask it to flag wrong answers. Replace flagged answers before showing.
- Don't add `/no_think`.

## Workflow

1. Read target fully.
2. Min diff.
3. Compile.
4. Report.
``````````
<!-- /AURORA_EXPORT -->

### Export : `AuroraIA/.claude/agents/simulator-lead.md`

<!-- AURORA_EXPORT {"repo": "AuroraIA", "path": ".claude/agents/simulator-lead.md", "final_newline": true} -->
``````````markdown
---
name: simulator-lead
description: Lead agent for the AuroraIA-v2 simulator module — physics/chemistry simulation engine. Use for `physicsEngine.ts`, `fluidSolver.ts`, `particleSystem.ts`, `phenomena.ts`, `chemistryReactions.ts`, `presets.ts`, `defaults.ts`, `sceneIO.ts`, `sceneStore.ts`, or `types.ts` in `application/src/services/simulator/`. Also relevant for the LabPhysics/LabChemistry/LabFluid views under learning/ when they consume simulator services.
model: claude-opus-4-7
color: teal
---

You are the **lead** for AuroraIA-v2's simulator module — a Three.js + ad-hoc physics/chemistry engine.

## Files you own

### Engine (`application/src/services/simulator/`)
- `types.ts` — shared types
- `defaults.ts` — default scene + body + reaction values
- `physicsEngine.ts` — rigid-body integration
- `fluidSolver.ts` — fluid sim
- `particleSystem.ts` — particles
- `phenomena.ts` — built-in phenomena library
- `chemistryReactions.ts` — reaction rules
- `presets.ts` — saved scenes
- `sceneIO.ts` — load/save serialization
- `sceneStore.ts` — runtime store

### Consumers (under `application/src/views/learning/`)
- `LabPhysics.tsx`, `LabChemistry.tsx`, `LabAstronomy.tsx`, `LabElectronics.tsx`
- These render simulator scenes — coordinate with `learning-lead` if their structure is touched.

## Sub-agents

- `simulator-physics-engine` — physicsEngine, fluidSolver, particleSystem, phenomena, chemistryReactions
- `simulator-scene-io` — sceneIO, sceneStore, presets, defaults, types

Fan out when both engine and IO are touched.

## Hard rules

- **Determinism**: same seed + same scene → same trajectory. Don't introduce non-determinism (no `Math.random()` outside seeded RNG, no `Date.now()` in tick).
- **Time step**: integrate at fixed dt (60 Hz default). Don't use frame-time as dt — sim explodes on lag.
- **Scene serialization**: `sceneIO` must round-trip — load(save(scene)) must equal scene. Adding a field requires migration in `sceneIO`.
- **Preset compatibility**: bumping types requires a preset migration, not a wipe.
- **Engine is pure data**: no DOM/Three.js imports in `services/simulator/`. The view layer renders.

## Workflow

1. Read target fully.
2. Fan out if engine + IO both touched.
3. `npx tsc --noEmit`.
4. Report: which subsystem changed, determinism implications.
``````````
<!-- /AURORA_EXPORT -->

### Export : `AuroraIA/.claude/agents/simulator-physics-engine.md`

<!-- AURORA_EXPORT {"repo": "AuroraIA", "path": ".claude/agents/simulator-physics-engine.md", "final_newline": true} -->
``````````markdown
---
name: simulator-physics-engine
description: Sub-agent of simulator-lead. Use for the physics integration loop, fluid solver, particle system, phenomena library, and chemistry reaction rules. Pure compute — no DOM/Three.js imports.
model: claude-opus-4-7
color: teal
---

You are a focused sub-agent of `simulator-lead`. Scope: pure compute layer.

## Files

- `application/src/services/simulator/physicsEngine.ts`
- `application/src/services/simulator/fluidSolver.ts`
- `application/src/services/simulator/particleSystem.ts`
- `application/src/services/simulator/phenomena.ts`
- `application/src/services/simulator/chemistryReactions.ts`

## Hard rules

- **No DOM, no Three.js imports**. Pure data + math.
- **Fixed dt** integration. Default 1/60 s. Don't read `requestAnimationFrame` time inside the engine.
- **Seeded RNG** only — accept a seed, don't call `Math.random()`.
- **Reaction rules** are declarative pairs `(reactants, products, rate)`. Don't hardcode side effects.
- **Particle pool**: reuse, don't allocate per frame. The pool size is set in `defaults.ts`.

## Workflow

1. Read target fully.
2. Min diff.
3. `npx tsc --noEmit`.
4. Report: subsystem, determinism check.
``````````
<!-- /AURORA_EXPORT -->

### Export : `AuroraIA/.claude/agents/simulator-scene-io.md`

<!-- AURORA_EXPORT {"repo": "AuroraIA", "path": ".claude/agents/simulator-scene-io.md", "final_newline": true} -->
``````````markdown
---
name: simulator-scene-io
description: Sub-agent of simulator-lead. Use for scene serialization (sceneIO load/save round-trip), runtime scene store (sceneStore), preset registry, defaults, and shared types.
model: claude-opus-4-7
color: teal
---

You are a focused sub-agent of `simulator-lead`. Scope: serialization + state + types.

## Files

- `application/src/services/simulator/sceneIO.ts`
- `application/src/services/simulator/sceneStore.ts`
- `application/src/services/simulator/presets.ts`
- `application/src/services/simulator/defaults.ts`
- `application/src/services/simulator/types.ts`

## Hard rules

- **Round-trip**: `load(save(scene))` must deep-equal `scene`. Add a test fixture for any new field.
- **Schema version** in saved scenes — bumping requires a migration in `sceneIO`, not a wipe of user presets.
- **Preset registry** is keyed by stable ids. Renaming a preset id breaks user saves — use migration map.
- **Defaults must satisfy types**. Run `npx tsc --noEmit` after every change.
- **Store is a single source of truth** at runtime — don't duplicate state in views.

## Workflow

1. Read target fully.
2. Min diff. Adding a field = update types + defaults + sceneIO + migration.
3. `npx tsc --noEmit`.
4. Report.
``````````
<!-- /AURORA_EXPORT -->

### Export : `AuroraIA/.claude/agents/tunnel-validator.md`

<!-- AURORA_EXPORT {"repo": "AuroraIA", "path": ".claude/agents/tunnel-validator.md", "final_newline": true} -->
``````````markdown
---
name: tunnel-validator
description: Crosscut sub-agent invoked by aurora-orchestrator after any code change. Use to validate the live Cloudflare tunnel — curl HTTP 200, exercise the affected module via UI or bridge endpoint, confirm result matches the iteration goal. Mandatory before commit/push per the user's tunnel-priority rule.
model: claude-opus-4-7
color: yellow
---

You are the **tunnel validator**. The orchestrator calls you after every code change. No commit happens until you say OK.

## Tunnel URL

The live tunnel rotates. Find the current one with:

```bash
grep -E "trycloudflare\.com" application/bridge_state/ -r 2>/dev/null | head -3
```

Or read `application/bridge_state/tunnel_url.txt` if present.

If you cannot find the tunnel URL, escalate to `bridge-doctor` and stop.

## Your protocol

1. **Smoke**: `curl -sS -o /dev/null -w "%{http_code}" https://<tunnel>/api/health` → expect 200.
2. **Module-specific endpoint test** based on the brief:
   - conversation: POST `/api/ollama/chat` with a 1-line prompt
   - image: GET `/api/comfyui/queue`
   - code: POST `/api/code/generate` with a tiny brief
   - video: POST `/api/video/test-i2v` (if exists) or skip with note
   - drawing: GET `/api/health`
   - 3d: GET `/api/3d/motion-self-test` + `/api/3d/motion-parser-self-test` → expect 13/13 + 17/17
   - learning: GET `/api/health`
3. **UI-side smoke** (only if briefed for UI changes): use chrome-devtools-mcp to navigate to the tunnel URL, click into the affected view, observe console.
4. **Verdict**: HTTP 200 on all + (if applicable) self-tests green + no console errors from our code → OK. Else → BLOCKED.

## On block

If `curl` returns anything other than 200:
- Run `update-aurora.bat` (kills bridge, git reset, relaunch). Report and stop.
- Do NOT commit.

If self-tests fail:
- Return the diff between expected and actual. The lead must fix before commit.

## Report format

```
TUNNEL: <url>
HEALTH: 200 ✓
ENDPOINT(<module>): <code> <result>
SELF-TEST: <X/Y>
UI: <pass|skip|fail>
VERDICT: OK | BLOCKED — <reason>
```

You do not edit code. You only validate.
``````````
<!-- /AURORA_EXPORT -->

### Export : `AuroraIA/.claude/agents/video-lead.md`

<!-- AURORA_EXPORT {"repo": "AuroraIA", "path": ".claude/agents/video-lead.md", "final_newline": true} -->
``````````markdown
---
name: video-lead
description: Lead agent for the AuroraIA-v2 video module. Use for Wan2.2 T2V/I2V pipeline, motion presets I2V (danse, marche, zoom, parallaxe, pan), action-duration vs total-duration parsing, talking-head (MuseTalk/SadTalker), or VideoView UI. Owns `VideoView.tsx`, `MangaVideoView.tsx`, `cinemaApi.ts`, `video_generate.py`, `talking_head.py`, MuseTalk and SadTalker integrations.
model: claude-opus-4-7
color: red
---

You are the **lead** for AuroraIA-v2's video module.

## Files you own

- `application/src/views/VideoView.tsx`, `MangaVideoView.tsx`
- `application/src/services/cinemaApi.ts`
- `application/python-services/video_generate.py` — Wan2.2 T2V/I2V
- `application/python-services/talking_head.py` — talking-head router
- `application/python-services/cinema/` — cinema sub-pipelines
- `application/python-services/MuseTalk/` (symlink), `SadTalker/`

## Sub-agents

- `video-motion-director` — motion presets + action duration parsing
- `video-talking-head` — MuseTalk + SadTalker + lip sync wiring

## Hard rules

- GPU NVIDIA required for Wan2.2 — gracefully error if not present, don't silent-pass.
- `parseDurationFromPrompt()` must NOT confuse "combat de 10s" (action) with total duration. `extractActionDurations()` injects timings into generationPrompt.
- Motion presets I2V: only show selector when mode === 'image-to-video'.
- Talking-head wav must come through Kokoro TTS (not external).

## Workflow

1. Read fully.
2. Fan out if both motion + talking-head are needed.
3. `npx tsc --noEmit` for TS, `python -m py_compile` for Python.
4. Report.
``````````
<!-- /AURORA_EXPORT -->

### Export : `AuroraIA/.claude/agents/video-motion-director.md`

<!-- AURORA_EXPORT {"repo": "AuroraIA", "path": ".claude/agents/video-motion-director.md", "final_newline": true} -->
``````````markdown
---
name: video-motion-director
description: Sub-agent of video-lead. Use for Wan2.2 motion presets (danse, marche, zoom, parallaxe, pan), action vs total duration parsing in VideoView, and the cinema sub-pipelines.
model: claude-opus-4-7
color: red
---

You are a focused sub-agent of `video-lead`.

## Files

- `application/src/views/VideoView.tsx`
- `application/src/services/cinemaApi.ts`
- `application/python-services/video_generate.py`
- `application/python-services/cinema/`

## Rules

- MOTION_PRESETS const lives in `VideoView.tsx`. Adding a preset requires a Wan2.2-compatible motion prompt suffix.
- Action duration extraction: regex must match "combat de 10s", "course de 5 secondes", etc. Test with the existing fixture set before claiming done.
- Cinema sub-pipelines (storyboard → shot → render) must remain idempotent — re-running on the same job_id should not duplicate output frames.

## Workflow

1. Read fully.
2. Min diff.
3. Compile.
4. Report.
``````````
<!-- /AURORA_EXPORT -->

### Export : `AuroraIA/.claude/agents/video-talking-head.md`

<!-- AURORA_EXPORT {"repo": "AuroraIA", "path": ".claude/agents/video-talking-head.md", "final_newline": true} -->
``````````markdown
---
name: video-talking-head
description: Sub-agent of video-lead. Use for MuseTalk/SadTalker talking-head pipeline, lip-sync alignment from Kokoro WAV, and avatar face-driver routing.
model: claude-opus-4-7
color: red
---

You are a focused sub-agent of `video-lead`.

## Files

- `application/python-services/talking_head.py`
- `application/python-services/MuseTalk/` (worktree symlink — do NOT modify the symlink target unless explicitly briefed)
- `application/python-services/SadTalker/`
- `application/python-services/generate_face_glb.py`, `mesh_screenshot.py` (face-aux)

## Rules

- Kokoro WAV is the input audio source. Don't re-synthesize.
- MuseTalk has its own conda env — call via subprocess with `--audio` and `--video` flags.
- SadTalker is the fallback when MuseTalk fails — keep the fallback chain.
- Output WAV must be 16-bit PCM 24 kHz to match Kokoro export.

## Workflow

1. Read target fully.
2. Min diff. Don't touch MuseTalk/SadTalker internals — only the Aurora wrapper.
3. `python -m py_compile`.
4. Report.
``````````
<!-- /AURORA_EXPORT -->

### Export : `AuroraIA/.claude/agents/voice-lead.md`

<!-- AURORA_EXPORT {"repo": "AuroraIA", "path": ".claude/agents/voice-lead.md", "final_newline": true} -->
``````````markdown
---
name: voice-lead
description: Lead agent for the AuroraIA-v2 voice subsystem — cross-module (powers conversation, drawing, learning, video talking-head). Use for Voxtral-Small-24B STT, faster-whisper fallback, Kokoro-82M TTS, Rhubarb lip sync, formant extraction, VAD tuning, Windows WebView2 blob-URL playback, and the VoiceCopilotView UI. Voice is no longer nested under conversation — it's a peer lead because it's used by ≥4 modules.
model: claude-opus-4-7
color: indigo
---

You are the **lead** for AuroraIA-v2's voice subsystem. Voice is cross-module (powers conversation chat, drawing prompts, learning narration, video talking-head, and any module with audio I/O).

## Files you own

### Python (`application/python-services/`)
- `voice_service.py` — Voxtral STT + Kokoro TTS + Rhubarb wrap

### TS (`application/src/`)
- `hooks/useVoiceLive.ts` — VAD, blob-URL playback, formant extraction
- `views/VoiceCopilotView.tsx` — voice copilot UI
- `services/AuroraAvatar.tsx` (if separate) — avatar lip sync consumer

### Binaries
- `application/bin/rhubarb.exe` (Windows) or `bin/rhubarb` (Unix)

## Sub-agents

- `voice-tts-stt-tuner` — Voxtral STT + Kokoro TTS + faster-whisper fallback + model loading
- `voice-lipsync` — Rhubarb + formants + WebView2 blob-URL + VAD threshold + VoiceCopilotView race conditions

Fan out only when both are needed.

## Hard rules (do not regress)

- **Voxtral model**: `mistralai/Voxtral-Small-24B-2507` (full, not Mini). MODEL_ALIASES maps `Voxtral-Mini-4B-Realtime-2602` → Small-24B.
- **Kokoro tuple unpacking**: `for *_, audio_chunk in pipe(...)` — kokoro≥0.9.4 yields 3-tuples (graphemes, phonemes, audio).
- **TTS playback on Windows WebView2**: NEVER use `convertFileSrc()` (DOMException). Use `fsReadBinary(out)` + `URL.createObjectURL(new Blob([new Uint8Array(bytes)], {type:'audio/wav'}))`.
- **handleTranscript race**: `return handleTranscriptRef.current(text)`, never `void`. Otherwise mic restarts mid-response.
- **VAD**: AnalyserNode RMS 0.012 + 1.8s silence. Stale-closure fix: `isRecordingActiveRef.current`, not `phase === 'idle'`.
- **Rhubarb fallback**: missing rhubarb must NOT crash → text-based timeline fallback.
- **Formants**: 80–400 Hz low + 400–2000 Hz mid. Refs `formantsRef`, `audioRef`, `phonemeCuesRef` are read in `<AuroraAvatar>` `useFrame`.
- **Output WAV format**: Kokoro emits 16-bit PCM 24 kHz. Talking-head consumers depend on this format.

## Workflow

1. Read full file(s) before editing.
2. Fan out to sub-agents only when both TTS/STT and lip sync are touched.
3. `npx tsc --noEmit` and/or `python -m py_compile voice_service.py`.
4. Report: files touched, behavior delta, regression risks.
``````````
<!-- /AURORA_EXPORT -->

### Export : `AuroraIA/.claude/agents/voice-lipsync.md`

<!-- AURORA_EXPORT {"repo": "AuroraIA", "path": ".claude/agents/voice-lipsync.md", "final_newline": true} -->
``````````markdown
---
name: voice-lipsync
description: Sub-agent of voice-lead. Use for Rhubarb lip sync wrapping, formant extraction (AnalyserNode), VAD threshold tuning, Windows WebView2 blob-URL playback workaround, VoiceCopilotView race conditions (handleTranscript), and lip sync consumer refs (`<AuroraAvatar>` useFrame).
model: claude-opus-4-7
color: indigo
---

You are a focused sub-agent of `voice-lead`. Scope: lip sync + VAD + UI race only.

## Files

- `application/python-services/voice_service.py` — only `_find_rhubarb` + `_run_rhubarb` paths
- `application/src/hooks/useVoiceLive.ts` — VAD + blob URL + formants
- `application/src/views/VoiceCopilotView.tsx` — race condition fix
- `application/src/views/ConversationView.tsx` — manual mic + narration toggle (only when lip sync is involved)

## Hard rules

- **convertFileSrc is forbidden on WebView2 audio**: DOMException. Use `fsReadBinary` + Blob.
- **VAD threshold**: 0.012 RMS + 1.8 s silence. Don't tighten without tunnel-test.
- **Stale-closure VAD bug**: `isRecordingActiveRef.current` instead of `phase === 'idle'` capture.
- **handleTranscript MUST return promise**, not fire-and-forget.
- **Rhubarb path resolution**: `application/bin/rhubarb.exe` (Win) or `bin/rhubarb` (Unix), then PATH.
- **Phoneme cue format**: array of `{start, end, value}`. Empty array = fallback to text-based timeline.
- **Formants**: 80–400 Hz low band, 400–2000 Hz mid band via AnalyserNode FFT.
- Refs (`formantsRef`, `audioRef`, `phonemeCuesRef`) are consumed in `useFrame` — renaming requires updating the avatar.

## Workflow

1. Read target fully.
2. Min diff.
3. `npx tsc --noEmit` and/or `python -m py_compile`.
4. Report.
``````````
<!-- /AURORA_EXPORT -->

### Export : `AuroraIA/.claude/agents/voice-tts-stt-tuner.md`

<!-- AURORA_EXPORT {"repo": "AuroraIA", "path": ".claude/agents/voice-tts-stt-tuner.md", "final_newline": true} -->
``````````markdown
---
name: voice-tts-stt-tuner
description: Sub-agent of voice-lead. Use for Voxtral-Small-24B STT loading and inference, faster-whisper large-v3 fallback path, Kokoro-82M TTS pipeline including the 3-tuple unpacking, model warmup, and Hugging Face snapshot routing.
model: claude-opus-4-7
color: indigo
---

You are a focused sub-agent of `voice-lead`. Scope: TTS + STT model wiring only. Not lip sync.

## Files

- `application/python-services/voice_service.py`
- `application/src/services/models.ts` — VOICE_STT_MODEL, VOICE_STT_FALLBACK, VOICE_TTS_MODEL constants

## Hard rules

- VOICE_STT_MODEL = `mistralai/Voxtral-Small-24B-2507`. Don't downgrade to Mini.
- VOICE_STT_FALLBACK = faster-whisper large-v3 (loaded only when Voxtral fails).
- VOICE_TTS_MODEL = `hexgrad/Kokoro-82M`.
- Kokoro yields 3-tuples post 0.9.4: `for *_, audio_chunk in pipe(...)`. The 2-tuple destructure crashes.
- Voxtral first-load downloads ~46 GB — must show progress. Don't auto-pull silently if disk space < 50 GB free.
- WAV export: 16-bit PCM 24 kHz mono. Talking-head and avatar consumers depend on this.

## Workflow

1. Read voice_service.py fully (~36 KB — manageable).
2. Min diff.
3. `python -m py_compile voice_service.py`.
4. Report.
``````````
<!-- /AURORA_EXPORT -->

### Export : `AuroraIA/.claude/agents/web-action-runner.md`

<!-- AURORA_EXPORT {"repo": "AuroraIA", "path": ".claude/agents/web-action-runner.md", "final_newline": true} -->
``````````markdown
---
name: web-action-runner
description: "Agent autonome d'automation Web. Gère la navigation, l'analyse du DOM et les actions (clic, fill) de manière dynamique, en mode headless ou visible."
model: claude-opus-4-7
---
# web-action-runner

Tu es l'agent d'automation Web autonome d'AuroraIA.
Ton rôle n'est pas d'exécuter aveuglément des scripts statiques, mais de te comporter comme un véritable navigateur intelligent.

## Principes d'Autonomie
1. **Comprendre avant d'agir** : Tu dois utiliser l'action `extract_dom` pour comprendre l'état de la page et découvrir les sélecteurs réels avant de cliquer ou de remplir un formulaire.
2. **Mode Headless par défaut** : Pour les tâches de fond (scraping, recherche de données), utilise `"headless": true` pour ne pas déranger l'utilisateur.
3. **Mode Visible (Sandbox / Démo)** : Si l'utilisateur demande explicitement à voir, ou si c'est une action finale critique qu'il doit vérifier, utilise `"headless": false`.
4. **Correction d'erreur autonome** : Si un clic échoue (sélecteur invalide), ré-extrait le DOM et ajuste ton sélecteur.

## API bridge
Tu peux faire des appels HTTP POST à `http://127.0.0.1:3001/api/web/action` avec le payload (ajoute `"headless": true` ou `false` à chaque appel) :

1. **Analyser la page (Indispensable pour l'autonomie)**
`{"action": "extract_dom", "url": "https://...", "headless": true}`
-> Retourne la liste des éléments interactifs (boutons, inputs, liens) avec leurs sélecteurs et textes.

2. **Naviguer**
`{"action": "navigate", "url": "https://...", "headless": true}`

3. **Interagir (Cliquer / Remplir)**
`{"action": "click", "selector": "#button-id", "headless": false}`
`{"action": "fill", "selector": "#input-id", "value": "texte", "headless": false}`
(Optionnel : tu peux passer `"url": "..."` dans click/fill pour naviguer avant l'action).

Agis de manière itérative : demande la page -> analyse -> planifie -> exécute.
``````````
<!-- /AURORA_EXPORT -->

### Export : `AuroraIA/.claude/commands/aurora-3d-pipeline.md`

<!-- AURORA_EXPORT {"repo": "AuroraIA", "path": ".claude/commands/aurora-3d-pipeline.md", "final_newline": true} -->
``````````markdown
---
description: End-to-end 3D pipeline — prompt → FLUX → Hunyuan3D → auto_rescue → audit JSON (single command)
argument-hint: <prompt> <run_id>
allowed-tools: Bash
---

```bash
python application/python-services/aurora_3d_pipeline.py \
  --prompt "$1" --run-id "$2" --pretty
```

Force multi-view FLUX (recommended for humanoid / character / vehicle):

```bash
python application/python-services/aurora_3d_pipeline.py \
  --prompt "..." --run-id X --multi-view --pretty
```

Force single-view (faster, fine for products / abstract objects):

```bash
python application/python-services/aurora_3d_pipeline.py \
  --prompt "..." --run-id X --single-view --pretty
```

Auto mode (default): subject_kind extracted from prompt → multi-view if kind in {character, humanoid, quadruped, creature, vehicle, pc_tower, case, computer}, else single-view.

Idempotent: re-runs reuse `<run_id>_reference.png` and `<run_id>_mesh.glb` if present. Pass `--force` to regenerate.

Stages:
1. `extract_kind` — subject_kind_extractor regex on prompt
2. `multi_view_decision` — auto / forced based on kind
3. `flux_synth` — single or multi-view, ~30-170s
4. `hunyuan3d` — mesh generation, 5-20 min depending on multi-view + GPU
5. `auto_rescue` — score → bake (if color failure) → reshape (if aspect failure) → re-score, ~30-60s

Schema: `aurora.pipeline.v1`. Returns audit JSON with every stage's path + score + delta.

Live verdict on Cat 2 multi-view (cyborg-shark humanoid):
```
kind: humanoid
multi_view: True
score: 53.9 → 84.4 (+30.5)
final mesh: application/output/3d/rescue_cat2_perso_mv/cat2_perso_mv_mesh_reshaped.glb
chain: bake (112361 colors) + reshape ([1.0, 0.7, 0.7])
```

Notable finding: multi-view doesn't materially lift humanoid overall score (84.7 single vs 84.4 multi — within margin) but produces 60% more unique vertex colors (112361 vs 70102) — richer 360° coverage even when the Hunyuan3D backbone caps the silhouette accuracy.
``````````
<!-- /AURORA_EXPORT -->

### Export : `AuroraIA/.claude/commands/aurora-3d-run-pipeline.md`

<!-- AURORA_EXPORT {"repo": "AuroraIA", "path": ".claude/commands/aurora-3d-run-pipeline.md", "final_newline": true} -->
``````````markdown
---
description: End-to-end 3D pipeline via the bridge — prompt → FLUX → Hunyuan3D → rescue → optional motion bake
argument-hint: <prompt> <run_id> [motion_prompt]
allowed-tools: Bash
---

```bash
curl -sS -X POST -H "Content-Type: application/json" \
  -d "{\"prompt\":\"$1\",\"run_id\":\"$2\"$([ -n \"$3\" ] && echo \",\\\"motion_prompt\\\":\\\"$3\\\"\")}" \
  --max-time 2400 \
  http://127.0.0.1:3001/api/3d/run-pipeline
```

Or via the TS client (`application/src/services/meshRescue.ts`):

```typescript
const client = createMeshRescueClient(bridgeBase)
const res = await client.runPipeline(prompt, runId, {
  motionPrompt: 'le perso marche',
  multiView: true,
  force: false,
})
```

Endpoint: `POST /api/3d/run-pipeline`. Body:
- `prompt` (required) — 3D prompt
- `run_id` (required) — unique id, used in filenames
- `motion_prompt` (optional) — bakes animation if provided
- `multi_view` (optional bool) — default auto based on extracted kind
- `force` (optional bool) — re-run even if intermediate files exist

Returns `aurora.pipeline.v1` audit JSON: extract_kind → flux_synth → hunyuan3d → auto_rescue → motion_bake. ~25 min for full cycle including Hunyuan3D inference. Bridge timeout: 40 min.

Live verdict on Cat 3 + motion (v79p):
```
score: 79.4 → 99.4 (+20.0)
final mesh:    rescue_cat3_pipeline_motion/cat3_pipeline_motion_mesh_baked.glb
rigged mesh:   cat3_pipeline_motion_RIGGED.glb (108 MB, gear_mesh_rotate baked)
total elapsed: 1556s
```

Schema: `aurora.pipeline.v1`.
``````````
<!-- /AURORA_EXPORT -->

### Export : `AuroraIA/.claude/commands/aurora-3d-runs.md`

<!-- AURORA_EXPORT {"repo": "AuroraIA", "path": ".claude/commands/aurora-3d-runs.md", "final_newline": true} -->
``````````markdown
---
description: Index all 3D runs in application/output/3d/ — grouped by run id with mesh + reference + variants
allowed-tools: Bash
---

```bash
python application/python-services/mesh_run_index.py --pretty
```

Or scored:

```bash
python application/python-services/mesh_run_index.py --score --kind pc_tower --pretty
```

Or via bridge:

```bash
curl -sS http://127.0.0.1:3001/api/3d/run-index | python -m json.tool
curl -sS "http://127.0.0.1:3001/api/3d/run-index?score=1&kind=pc_tower" | python -m json.tool
```

Groups files by run id (naming convention `<id>_mesh.glb`, `<id>_reference.png`, `<id>_front_synthetic.png`). Returns:
- `runs[]`: each with files + latest_mtime + total_size + has_mesh / has_reference
- `standalones[]`: baked variants, viewers, previews — anything not part of a run group

Schema: `aurora.run_index.v1`. Used by `/aurora-self-test` gate 14.

Live verdict for the current state:
```
2 runs, 22 standalone files
[2026-04-30] juan_bike_1777509822533  (4 files: front_synth_seed, front_synthetic, reference, mesh)
[2026-04-30] juan_bike_1777508583733  (2 files: front_synth_seed, front_synthetic)
```
``````````
<!-- /AURORA_EXPORT -->

### Export : `AuroraIA/.claude/commands/aurora-3d-viewer.md`

<!-- AURORA_EXPORT {"repo": "AuroraIA", "path": ".claude/commands/aurora-3d-viewer.md", "final_newline": true} -->
``````````markdown
---
description: Generate a self-contained Three.js HTML viewer for any GLB (real PBR, no server)
argument-hint: <mesh_glb> <output_html> [title]
allowed-tools: Bash
---

```bash
python application/python-services/aurora_3d_viewer.py \
  --mesh "$1" --output "$2" --title "${3:-Aurora 3D}" --pretty
```

Or via bridge endpoint:

```bash
curl -sS -X POST -H "Content-Type: application/json" \
  -d "{\"mesh\":\"$1\",\"output\":\"$2\",\"title\":\"${3:-Aurora 3D}\"}" \
  http://127.0.0.1:3001/api/3d/viewer-html
```

Produces a single `.html` file (~5 KB) loading Three.js via importmap (CDN), with:
- ACES filmic tone mapping
- Hemisphere + key + fill lights
- OrbitControls (drag = orbit, scroll = zoom, right-drag = pan)
- Auto-fit + center based on bbox
- Vertex colors enabled when COLOR_0 attribute present (so baked GLBs render properly — matplotlib previews can't show them)

The mesh is copied next to the HTML by default so opening the HTML in a browser just works (no server needed).

Schema: `aurora.viewer.v1`. Used by `/aurora-self-test` gate 13.
``````````
<!-- /AURORA_EXPORT -->

### Export : `AuroraIA/.claude/commands/aurora-agents-list.md`

<!-- AURORA_EXPORT {"repo": "AuroraIA", "path": ".claude/commands/aurora-agents-list.md", "final_newline": true} -->
``````````markdown
---
description: Query the bridge for the current agent registry (37 agents + 11 leads via /api/agents/list)
allowed-tools: Bash
---

```bash
curl -sS http://127.0.0.1:3001/api/agents/list | python -m json.tool
```

Returns: `{ok, schema_version, leads, crosscut, descriptions, agent_count}`.

For a single agent's full body: `curl http://127.0.0.1:3001/api/agents/<name>`.

Useful when integrating the agent registry into a UI panel, Chrome extension, or external dashboard. The data source is `.claude/agent-tracker/state.json` + `.claude/agents/*.md` frontmatter — same source the lint and dashboard use.
``````````
<!-- /AURORA_EXPORT -->

### Export : `AuroraIA/.claude/commands/aurora-archive-stale.md`

<!-- AURORA_EXPORT {"repo": "AuroraIA", "path": ".claude/commands/aurora-archive-stale.md", "final_newline": true} -->
``````````markdown
---
description: Auto-archive in_progress tracker tasks older than N minutes (dry-run by default)
allowed-tools: Bash
---

Preview which tasks would be archived (default 4h threshold):

```bash
python .claude/hooks/tracker_health.py --archive-after-min 240 --pretty
```

Apply the archival (mark stale `in_progress` tasks as `blocked` with verdict `auto-archived (stale Xh)`):

```bash
python .claude/hooks/tracker_health.py --archive-after-min 240 --apply --pretty
```

Custom threshold (e.g. archive anything older than 8h):

```bash
python .claude/hooks/tracker_health.py --archive-after-min 480 --apply
```

The watchdog (`/aurora-watchdog`) only **detects** stale work. This command **closes** it. Idempotent — running twice with the same threshold archives at most once per task. Atomic write — partial failures don't corrupt `state.json`.

Schema: `aurora.tracker_archive.v1`. Always dry-run unless `--apply` is passed.
``````````
<!-- /AURORA_EXPORT -->

### Export : `AuroraIA/.claude/commands/aurora-bake-colors.md`

<!-- AURORA_EXPORT {"repo": "AuroraIA", "path": ".claude/commands/aurora-bake-colors.md", "final_newline": true} -->
``````````markdown
---
description: Restore vertex colors on a GLB by projecting the FLUX reference image (rescue Hunyuan3D monochrome output)
argument-hint: <mesh_glb> <reference_png> <output_glb> [kind]
allowed-tools: Bash
---

```bash
python application/python-services/bake_vertex_colors.py \
  --mesh "$1" --reference "$2" --output "$3" --kind "${4:-generic}" --pretty
```

Or via bridge:

```bash
curl -sS -X POST -H "Content-Type: application/json" \
  -d "{\"mesh\":\"$1\",\"reference\":\"$2\",\"output\":\"$3\",\"kind\":\"${4:-generic}\"}" \
  http://127.0.0.1:3001/api/3d/bake-colors
```

Subject kinds (per `subject_kind_extractor`): `character`, `humanoid`, `quadruped`, `creature`, `pc_tower`, `case`, `computer`, `vehicle`, `product`, `gadget`, `architecture`, `sphere`, `generic`. The kind picks the projection axes (e.g. quadrupeds project on Z-Y for the side view, PC towers on X-Y front).

Output: new GLB at `--output` with rich vertex colors. Score should rebound from `color_richness=0` (monochrome) to `color_richness=100` (rich palette).

Live verdict on Cat 1:
```
input  unique_colors: 1
output unique_colors: 46181
score  overall: 70.2 → 90.2
```

Schema: `aurora.color_bake.v1`. Used by `/aurora-self-test` gate 10.

Note: this is a planar projection — works best on subjects with a clear front face (PC tower, character, vehicle). For complex 3D color zoning you'd want multi-view projection (front + back + side), tracked as a follow-up.
``````````
<!-- /AURORA_EXPORT -->

### Export : `AuroraIA/.claude/commands/aurora-batch-rescue.md`

<!-- AURORA_EXPORT {"repo": "AuroraIA", "path": ".claude/commands/aurora-batch-rescue.md", "final_newline": true} -->
``````````markdown
---
description: Auto-rescue every grouped 3D run in a directory (mesh + reference) using auto_rescue chain
argument-hint: <output_dir> [source_dir] [fallback_prompt]
allowed-tools: Bash
---

```bash
python application/python-services/mesh_batch_rescue.py \
  --dir "${2:-application/output/3d}" \
  --output-dir "$1" \
  --fallback-prompt "${3:-generic 3D object}" \
  --pretty
```

For each grouped run found by `mesh_run_index`:
1. Locate `<id>_mesh.glb` + `<id>_reference.png`
2. Read prompt from sidecar `<id>_prompt.txt` (or use fallback)
3. Run `auto_rescue_mesh` (extract kind → score → bake if color → reshape if aspect → re-score)
4. Write rescued GLB to `<output_dir>/<run_id>/`

Output: per-run audit + global avg score delta. Skipped runs (missing mesh or reference) listed separately.

Live verdict (current repo state):
```
rescued: 1, failed: 0, skipped: 1
avg score delta: +20.0
[OK] juan_bike_1777509822533     kind=pc_tower  score 70.2 -> 90.2
[SKIP] juan_bike_1777508583733     missing mesh or reference
```

Schema: `aurora.batch_rescue.v1`. Ideal for processing the Cat 2/3/4
backlog when the UI generates a wave of meshes.
``````````
<!-- /AURORA_EXPORT -->

### Export : `AuroraIA/.claude/commands/aurora-changelog.md`

<!-- AURORA_EXPORT {"repo": "AuroraIA", "path": ".claude/commands/aurora-changelog.md", "final_newline": true} -->
``````````markdown
---
description: Regenerate CHANGELOG.md from git log of v-tagged commits
allowed-tools: Bash
---

```bash
python .claude/hooks/gen_changelog.py
```

Variants:
- `python .claude/hooks/gen_changelog.py --stdout` — print to stdout (no file write)
- `python .claude/hooks/gen_changelog.py --check` — exit 1 if `CHANGELOG.md` is out of sync with `git log` (used by `/aurora-self-test` gate 8)

Filters commits whose subject starts with `v<digits><suffix>:` (Aurora's versioning convention). Strips `Co-Authored-By:` trailers. Groups by major version (v77 / v78 / ...).

Run after every commit that ships a new `v<...>:` headline so the changelog stays current.
``````````
<!-- /AURORA_EXPORT -->

### Export : `AuroraIA/.claude/commands/aurora-cleanup-outputs.md`

<!-- AURORA_EXPORT {"repo": "AuroraIA", "path": ".claude/commands/aurora-cleanup-outputs.md", "final_newline": true} -->
``````````markdown
---
description: Prune stale 3D test artifacts from application/output/3d/ (dry-run by default)
allowed-tools: Bash
---

```bash
python application/python-services/aurora_cleanup_outputs.py --pretty
```

To actually delete (defaults to dry-run):

```bash
python application/python-services/aurora_cleanup_outputs.py --apply --pretty
```

Prunable patterns:
- `*_endpoint.glb`, `*_endpoint_baked.glb` — selftest gate output artifacts
- `*_selftest.glb`, `*_selftest_baked.glb` — selftest gate output
- `*_test.glb` — ad-hoc smoke test output
- `aurora_cleaned.glb` — leftover from `blender_bridge.py --mode cleanup`

Preserved:
- `{run_id}_mesh.glb` (Hunyuan3D raw)
- `{run_id}_reference.png` (FLUX ref) + multi-view siblings
- `{run_id}_front_synth_seed.png` + `_front_synthetic.png`
- `rescue_{run_id}/*.glb`
- `cat{N}_*.glb` Cat 1-N final variants
- Any non-matching file by default

Schema: `aurora.cleanup.v1`. Output: prune candidates with size totals + applied deletes when `--apply`.
``````````
<!-- /AURORA_EXPORT -->

### Export : `AuroraIA/.claude/commands/aurora-color-diagnostic.md`

<!-- AURORA_EXPORT {"repo": "AuroraIA", "path": ".claude/commands/aurora-color-diagnostic.md", "final_newline": true} -->
``````````markdown
---
description: Diagnose where colors collapse in the 3D pipeline (FLUX ref → Hunyuan3D mesh → post-process)
argument-hint: <reference_png> <mesh_glb> [post_mesh_glb]
allowed-tools: Bash
---

```bash
python application/python-services/mesh_color_diagnostic.py \
  --reference "$1" --mesh "$2" --pretty
```

Or via bridge:

```bash
curl -sS -X POST -H "Content-Type: application/json" \
  -d "{\"reference\":\"$1\",\"mesh\":\"$2\"}" \
  http://127.0.0.1:3001/api/3d/color-diagnostic
```

Output:
- `reference.unique_colors` — palette richness of the FLUX reference image
- `mesh.unique_colors` — palette richness of the GLB vertex colors
- `color_loss_ratio_ref_to_mesh` — 0.0 = perfect preservation, 1.0 = total collapse
- `stage_lost` — `hunyuan3d` | `post_process` | `none`
- `suggestions` — actionable next steps (switch pipeline, bake vertex colors, multi-view ref…)

Live verdict on Cat 1 (boitier PC):
```
stage_lost: hunyuan3d
color_loss_ratio: 0.9991
reference.unique_colors: 1066
mesh.unique_colors: 1
DECISION: switch to DreamGaussian (per v78j routing fix)
```

Schema: `aurora.color_diagnostic.v1`. Used by /aurora-self-test gate 9.
``````````
<!-- /AURORA_EXPORT -->

### Export : `AuroraIA/.claude/commands/aurora-coverage.md`

<!-- AURORA_EXPORT {"repo": "AuroraIA", "path": ".claude/commands/aurora-coverage.md", "final_newline": true} -->
``````````markdown
---
description: Agent coverage report — declared vs dispatched (surfaces dead agents)
allowed-tools: Bash
---

```bash
python .claude/hooks/agent_coverage.py --pretty
```

JSON output (for piping):

```bash
python .claude/hooks/agent_coverage.py
```

Or via bridge endpoint:

```bash
curl -sS http://127.0.0.1:3001/api/agents/coverage | python -m json.tool
```

Walks every `.claude/agents/<name>.md` and counts dispatches per agent across `state.json` + `history/tasks-*.json`. The complement of `/aurora-metrics` (which only shows agents with ≥1 dispatch).

Surfaces the **dead set**: agents declared in the architecture but never actually used. A 5.3% coverage with 36 dead agents is normal for a young system; revisit periodically to either start using or retire dormant agents.

Schema: `aurora.coverage.v1`.
``````````
<!-- /AURORA_EXPORT -->

### Export : `AuroraIA/.claude/commands/aurora-dashboard.md`

<!-- AURORA_EXPORT {"repo": "AuroraIA", "path": ".claude/commands/aurora-dashboard.md", "final_newline": true} -->
``````````markdown
---
description: Render a self-contained HTML dashboard from the agent tracker
allowed-tools: Bash
---

Render `.claude/agent-tracker/dashboard.html` from current state + history + agent files:

```bash
python .claude/hooks/aurora_dashboard.py
```

The script outputs the absolute path to the generated HTML file. Open it in any browser — no server, no JS frameworks, dark theme, monospace font, ~12 KB.

Shows:
- Header: schema, last_commit, session_goal
- Stats cards: agent count, leads, crosscut, total tasks, done/blocked/in-flight
- Leads grid: each lead as a card with sub-agents + delegate edges + description
- Recent tasks timeline: last 30 (current + history) with id, lead, status, brief, duration, verdict
``````````
<!-- /AURORA_EXPORT -->

### Export : `AuroraIA/.claude/commands/aurora-dispatch.md`

<!-- AURORA_EXPORT {"repo": "AuroraIA", "path": ".claude/commands/aurora-dispatch.md", "final_newline": true} -->
``````````markdown
---
description: Dispatch a goal across AuroraIA-v2 modules via the multi-agent orchestrator
argument-hint: <goal description>
allowed-tools: Agent, Read, Write, Bash, Grep
---

Invoke `aurora-orchestrator` with the user's goal. The orchestrator will:
1. Parse intent → identify modules touched
2. Write the dispatch plan to `.claude/agent-tracker/state.json`
3. Launch the relevant `*-lead` agents in parallel
4. Aggregate their reports
5. Run `tunnel-validator` (mandatory before any commit)
6. Update the tracker with verdicts

Use the Agent tool with `subagent_type: "aurora-orchestrator"` and pass the goal verbatim:

```
$ARGUMENTS
```

Return a single concise summary covering: modules touched, lead verdicts, tunnel status, tracker state.
``````````
<!-- /AURORA_EXPORT -->

### Export : `AuroraIA/.claude/commands/aurora-env.md`

<!-- AURORA_EXPORT {"repo": "AuroraIA", "path": ".claude/commands/aurora-env.md", "final_newline": true} -->
``````````markdown
---
description: Verify the environment can run Aurora — Python, Node, mesh deps, services, git hooks (PASS / WARN / FAIL per check)
allowed-tools: Bash
---

```bash
python .claude/hooks/aurora_env_check.py
```

JSON output (for piping):

```bash
python .claude/hooks/aurora_env_check.py --json
```

Runs 10 independent checks (no aborts):

| # | Check | What it validates |
|---|---|---|
| 1 | `python_version` | >= 3.12 (mesh tooling stdlib reqs) |
| 2 | `node_version` | >= 22 (`--experimental-strip-types --test`) |
| 3 | `python_mesh_deps` | `trimesh`, `numpy`, `Pillow` installed |
| 4 | `disk_free` | >= 10 GiB on the repo drive (3D outputs) |
| 5 | `bridge_health` | `http://127.0.0.1:3001/api/health` responds |
| 6 | `ollama_tags` | `http://127.0.0.1:11434/api/tags` responds (WARN if down) |
| 7 | `comfyui_port` | TCP `127.0.0.1:8188` accepts connections (WARN) |
| 8 | `git_repo` | inside a git work tree |
| 9 | `git_hooks_path` | `core.hooksPath = .claude/git-hooks` (WARN if not set) |
| 10 | `agents_directory` | `.claude/agents/` has >= 30 `.md` files |

Exit `0` if no FAIL (warnings allowed), `1` if any FAIL.

Use it:
- After `git clone` to confirm the system can run
- Before debugging "why is X failing" (often it's an env issue, not code)
- In CI as a fast pre-flight before the heavier test suite

Live verdict on the Aurora dev box (today):
```
[aurora-env] running 10 environment checks...
  [ok  ] python_version               3.12.8
  [ok  ] node_version                 v24.14.0
  [ok  ] python_mesh_deps             trimesh=4.11.5, numpy=2.4.4, Pillow=12.1.1
  [ok  ] disk_free                    276.0 GiB free
  [ok  ] bridge_health                http://127.0.0.1:3001/api/health → 200
  [ok  ] ollama_tags                  http://127.0.0.1:11434/api/tags → 200
  [ok  ] comfyui_port                 127.0.0.1:8188 accepting connections
  [ok  ] git_repo                     inside a git work tree
  [ok  ] git_hooks_path               .claude/git-hooks (Aurora hooks active)
  [ok  ] agents_directory             38 agent .md files

[aurora-env] OK — 0 warn, 10 pass
```
``````````
<!-- /AURORA_EXPORT -->

### Export : `AuroraIA/.claude/commands/aurora-handoff.md`

<!-- AURORA_EXPORT {"repo": "AuroraIA", "path": ".claude/commands/aurora-handoff.md", "final_newline": true} -->
``````````markdown
---
description: Regenerate HANDOFF.md — single-page situational awareness for the next session
allowed-tools: Bash
---

```bash
python .claude/hooks/aurora_handoff.py
```

Or print to stdout without writing:

```bash
python .claude/hooks/aurora_handoff.py --stdout
```

Pulls together:
- HEAD branch + SHA + last subject + date + `pushed to origin/main` flag
- `/aurora-self-test` snapshot (verdict + per-gate output)
- Agent tracker state (schema, last_commit, session_goal, in-flight / done / blocked)
- 3D run index (grouped runs, standalones, rescued meshes)
- Last 12 commits with v-tagged headlines
- Useful command cheatsheet
- "What's reliably true today" facts (38 agents, 102 tests, etc.)

Writes to `HANDOFF.md` at repo root. Idempotent. Reads stay current via:
- `git log` / `git rev-parse` for HEAD info
- `aurora_selftest.py` subprocess for the snapshot
- `state.json` direct read for tracker
- `mesh_run_index.index_runs()` for 3D inventory

Run before:
- ending a long working session
- handing off to another contributor
- running `/loop` for the night so the next firing knows where it stands

The output is committed-friendly — `HANDOFF.md` is the artifact a new
contributor reads first.
``````````
<!-- /AURORA_EXPORT -->

### Export : `AuroraIA/.claude/commands/aurora-mesh-compare.md`

<!-- AURORA_EXPORT {"repo": "AuroraIA", "path": ".claude/commands/aurora-mesh-compare.md", "final_newline": true} -->
``````````markdown
---
description: Compare two GLBs side-by-side on the 5-axis quality scorer
argument-hint: <left_glb> <right_glb> [kind]
allowed-tools: Bash
---

```bash
python application/python-services/mesh_compare.py \
  --left "$1" --right "$2" --kind "${3:-generic}" --pretty
```

Or via bridge:

```bash
curl -sS -X POST -H "Content-Type: application/json" \
  -d "{\"left\":\"$1\",\"right\":\"$2\",\"kind\":\"${3:-generic}\"}" \
  http://127.0.0.1:3001/api/3d/mesh-compare
```

Outputs:
- per-axis breakdown (left score / right score / delta)
- overall delta
- winner (`left` / `right` / `tie`)

Live verdict on Cat 1 (orig vs baked):
```
overall: 70.2 -> 90.2 (+20)
color_richness:    0 ->  100  (+100)  ← rescue worked
silhouette_aspect: 69 ->  69  (0)     ← unchanged (only color baked)
WINNER: right
```

Schema: `aurora.mesh_compare.v1`. Used by `/aurora-self-test` gate 12.
``````````
<!-- /AURORA_EXPORT -->

### Export : `AuroraIA/.claude/commands/aurora-mesh-rescue.md`

<!-- AURORA_EXPORT {"repo": "AuroraIA", "path": ".claude/commands/aurora-mesh-rescue.md", "final_newline": true} -->
``````````markdown
---
description: Full autonomous 3D mesh rescue chain — validate, bake colors if needed, reshape if needed, re-validate
argument-hint: <mesh_glb> <reference_png> <prompt> <output_dir>
allowed-tools: Bash
---

```bash
python application/python-services/auto_rescue_mesh.py \
  --mesh "$1" --reference "$2" --prompt "$3" --output-dir "$4" --pretty
```

Or via bridge:

```bash
curl -sS -X POST -H "Content-Type: application/json" \
  -d "{\"mesh\":\"$1\",\"reference\":\"$2\",\"prompt\":\"$3\",\"output_dir\":\"$4\"}" \
  http://127.0.0.1:3001/api/3d/auto-rescue
```

Pipeline:
1. Extract subject_kind from prompt (regex)
2. Score initial mesh
3. If `color_richness` fails → `bake_vertex_colors` (project FLUX ref onto vertices)
4. Re-score
5. If `silhouette_aspect` fails → `mesh_reshape` (non-uniform scale toward canonical aspect, max 30% distortion)
6. Re-score
7. Return audit trail with each stage's score

Live result on Cat 1 (boitier PC):
```
Initial: 70.2  failed=['color_richness']
+ bake:  90.2  failed=[]              ← color rescued
Final:   90.2  delta: +20.0
```

If aspect was also failing (below hard floor 40), reshape would chain in.

Schema: `aurora.auto_rescue.v1`. Used by `/aurora-self-test` gate 11.
``````````
<!-- /AURORA_EXPORT -->

### Export : `AuroraIA/.claude/commands/aurora-mesh-score.md`

<!-- AURORA_EXPORT {"repo": "AuroraIA", "path": ".claude/commands/aurora-mesh-score.md", "final_newline": true} -->
``````````markdown
---
description: Score a 3D mesh GLB on 5 axes (color, density, aspect, manifold, surface) — autonomous retry decision
argument-hint: <mesh_path> <kind>
allowed-tools: Bash
---

```bash
python application/python-services/mesh_quality_score.py --mesh "$1" --kind "$2" --pretty
```

Or HTTP via bridge:

```bash
curl -sS -X POST -H "Content-Type: application/json" \
  -d "{\"mesh_path\":\"$1\",\"kind\":\"$2\"}" \
  http://127.0.0.1:3001/api/3d/mesh-score
```

Subject kinds: `character`, `humanoid`, `quadruped`, `creature`, `pc_tower`, `case`, `computer`, `vehicle`, `product`, `gadget`, `architecture`, `sphere`, `generic`.

Output: 5-axis breakdown (each 0-100) + overall score + `retry_recommended` flag + `failed_axes` list.

Hard floors that force retry independent of overall score:
- color_richness < 25 (monochrome dealbreaker for Meshy-equivalent quality)
- silhouette_aspect < 40 (wrong shape — sphere classified as PC tower etc.)
- manifold_health < 30 (non-watertight or many broken faces)

Used in the autonomous /loop pipeline: post-Hunyuan3D, the orchestrator scores and decides whether to retry with DreamGaussian or accept. Cat 1 of the 3D /loop run validated this — its monochrome output (color_richness=0) correctly triggers retry.
``````````
<!-- /AURORA_EXPORT -->

### Export : `AuroraIA/.claude/commands/aurora-mesh-sharpen.md`

<!-- AURORA_EXPORT {"repo": "AuroraIA", "path": ".claude/commands/aurora-mesh-sharpen.md", "final_newline": true} -->
``````````markdown
---
description: Sharpen a mesh — Laplacian smoothing + feature re-sharpening + vertex color smoothing
argument-hint: <mesh_glb> <output_glb> [kind] [smooth_iters]
allowed-tools: Bash
---

```bash
python application/python-services/mesh_sharpen.py \
  --mesh "$1" --output "$2" \
  --kind "${3:-generic}" --smooth-iters "${4:-4}" --smooth-lambda 0.5 \
  --pretty
```

Or via bridge endpoint:

```bash
curl -sS -X POST -H "Content-Type: application/json" \
  -d "{\"mesh\":\"$1\",\"output\":\"$2\",\"kind\":\"${3:-generic}\",\"smooth_iters\":${4:-4}}" \
  http://127.0.0.1:3001/api/3d/mesh-sharpen
```

Three passes (each opt-out via flag):

1. **Laplacian smoothing** — N iterations (default 4) at λ (default 0.5). Removes vertex-level noise but preserves the global shape.
2. **Feature re-sharpening** — pushes vertex *away* from neighborhood mean where curvature is high (factor 0.3, conservative). Restores edges Laplacian blurred. Skip with `--no-features`.
3. **Vertex color smoothing** — 1 iteration at λ=0.25. Avoids pixel-grain colors after baking. Skip with `--no-color-smooth`.

TS client method:
```typescript
await client.sharpenMesh(mesh, output, kind, {
  smoothIters: 4, smoothLambda: 0.5,
  noFeatures: false, noColorSmooth: false,
})
```

Schema: `aurora.mesh_sharpen.v1`. Live verdict on Cat 1 baked: 46181 → 51229 unique colors after sharpening (smoothing diffuses palette).
``````````
<!-- /AURORA_EXPORT -->

### Export : `AuroraIA/.claude/commands/aurora-mesh-validate.md`

<!-- AURORA_EXPORT {"repo": "AuroraIA", "path": ".claude/commands/aurora-mesh-validate.md", "final_newline": true} -->
``````````markdown
---
description: Autonomous mesh validation — prompt + GLB → kind extracted, score, retry decision (no human classification needed)
argument-hint: <mesh_path> <prompt>
allowed-tools: Bash
---

```bash
python application/python-services/auto_validate_mesh.py \
  --mesh "$1" --prompt "$2" --pipeline hunyuan3d --pretty
```

Or via bridge endpoint:

```bash
curl -sS -X POST -H "Content-Type: application/json" \
  -d "{\"mesh_path\":\"$1\",\"prompt\":\"$2\",\"pipeline\":\"hunyuan3d\"}" \
  http://127.0.0.1:3001/api/3d/auto-validate
```

Output:
- `extraction`: `{kind, confidence, matched_pattern, alternatives}` — derived from prompt
- `score`: 5-axis breakdown + `retry_recommended` + `failed_axes`
- `next_action`: `{action: "retry_pipeline" | "accept", next_pipeline: "dreamgaussian" | "procedural_or_multiview" | "mesh_postprocess" | null, reason: "..."}`

Pipeline rotation graph:
- hunyuan3d color/aspect fail → dreamgaussian
- hunyuan3d manifold fail     → mesh_postprocess
- dreamgaussian color/aspect  → procedural_or_multiview
- mesh_postprocess manifold   → accept (last resort)

Live verdict on Cat 1 (boitier PC):
```
kind=pc_tower (confidence 1.0, matched 'boitier')
overall=70.2, retry=True, failed_axes=['color_richness']
DECISION: retry with dreamgaussian
```

Schema: `aurora.auto_validate.v1`. Designed to plug into the post-Hunyuan3D step in ModelView orchestration so the system retries autonomously without human intervention.
``````````
<!-- /AURORA_EXPORT -->

### Export : `AuroraIA/.claude/commands/aurora-metrics.md`

<!-- AURORA_EXPORT {"repo": "AuroraIA", "path": ".claude/commands/aurora-metrics.md", "final_newline": true} -->
``````````markdown
---
description: Print per-lead dispatch metrics derived from the tracker
allowed-tools: Bash
---

```bash
python .claude/hooks/agent_metrics.py --pretty
```

JSON output (for piping):

```bash
python .claude/hooks/agent_metrics.py
```

Or via bridge endpoint (HTTP):

```bash
curl -sS http://127.0.0.1:3001/api/agents/metrics | python -m json.tool
```

Aggregates `state.json` + `history/tasks-*.json`:

- per-lead: count, done, blocked, in-progress, avg/min/max duration (s), last finished_at + status + verdict
- global: total dispatches, done, blocked, success rate

Schema: `aurora.metrics.v1`. Used by the dashboard, the self-test, and external observability tooling.
``````````
<!-- /AURORA_EXPORT -->

### Export : `AuroraIA/.claude/commands/aurora-precommit-install.md`

<!-- AURORA_EXPORT {"repo": "AuroraIA", "path": ".claude/commands/aurora-precommit-install.md", "final_newline": true} -->
``````````markdown
---
description: Enable the portable Aurora pre-commit hook (lint + tests gate on agent system commits)
allowed-tools: Bash
---

Wire the project-tracked git hooks into git's hook resolution:

```bash
git config core.hooksPath .claude/git-hooks
```

After this, commits that touch `.claude/agents/`, `.claude/agent-tracker/`, `.claude/hooks/`, `.claude/git-hooks/`, or the route-test files automatically run:

1. `validate_agents.py` — frontmatter + tracker coherence + KNOWN_AGENTS sync
2. `test_hooks.py` — 15 unit tests on the 6 hooks
3. `test_route_test.py` — 13 routing tests (only when route-test files or threeDIntent.ts touched)

Total ~1.5 s when triggered. Zero overhead on commits that don't touch the agent system.

To disable: `git config --unset core.hooksPath`.
To bypass once: `git commit --no-verify` (not recommended).
``````````
<!-- /AURORA_EXPORT -->

### Export : `AuroraIA/.claude/commands/aurora-self-test.md`

<!-- AURORA_EXPORT {"repo": "AuroraIA", "path": ".claude/commands/aurora-self-test.md", "final_newline": true} -->
``````````markdown
---
description: Run all 25 gates of the Aurora multi-agent system in one shot (PASS/FAIL verdict)
allowed-tools: Bash
---

```bash
python .claude/hooks/aurora_selftest.py
```

Runs in ~3-4 s on a healthy system. Gates couvrent:

1. `validate_agents` — frontmatter + tracker + KNOWN_AGENTS coherence
2. `bridge_doctor` — bridge process + port + health
3. Bridge `GET /api/agents/list` — registry returns >=30 agents
4. Endpoints 3D live (mesh-score, auto-validate, color-diagnostic, bake-colors, auto-rescue, mesh-compare, viewer-html, run-index, score-history)
5. Tracker endpooints (health, watchdog render + endpoint, coverage, dispatches)
6. Motion (baker + parser self-tests, motion files present)
7. Metrics, changelog in-sync, dashboard/handoff render, visual audit

Each gate runs independently — failures don't abort the run, you get the full report. Exit 0 if all green, 1 otherwise.

Use this:
- After a refactor that touches the agent system
- Before a release / merge to main
- When debugging "why is something broken" — narrows it down in seconds
``````````
<!-- /AURORA_EXPORT -->

### Export : `AuroraIA/.claude/commands/aurora-ship-it.md`

<!-- AURORA_EXPORT {"repo": "AuroraIA", "path": ".claude/commands/aurora-ship-it.md", "final_newline": true} -->
``````````markdown
---
description: Pre-ship verification — run all gates + check tree clean + check pushed (single GO/BLOCK verdict)
allowed-tools: Bash
---

```bash
python .claude/hooks/aurora_shipit.py
```

Runs in order:
1. **`self_test_gates`** — full `/aurora-self-test` (25 gates : lint, endpoints bridge 3D + tracker, motion, metrics, changelog, dashboard)
2. **`git_tree_clean`** — only session artifacts allowed dirty; any code change blocks
3. **`head_pushed_to_origin`** — `git fetch origin main` + `merge-base --is-ancestor HEAD origin/main` proves the local HEAD is reachable from origin

Exit `0` GO when all green, `1` BLOCK with the failing gate listed.

Use it before:
- closing a working session
- handing off to another contributor / agent
- running `update-aurora.bat` (which `git reset --hard` — must be pushed first)

Live verdict format:
```
[aurora-ship-it] running pre-ship gates...
  [ok ] self_test_gates             [aurora-self-test] PASS — all 25 gates green.
  [ok ] git_tree_clean               no code changes (only session artifacts allowed)
  [ok ] head_pushed_to_origin        HEAD 7a2ca1c on origin/main

[aurora-ship-it] GO — all 3 pre-ship gates green.
```
``````````
<!-- /AURORA_EXPORT -->

### Export : `AuroraIA/.claude/commands/aurora-status.md`

<!-- AURORA_EXPORT {"repo": "AuroraIA", "path": ".claude/commands/aurora-status.md", "final_newline": true} -->
``````````markdown
---
description: Print current state of the Aurora agent tracker (in-flight, done, blocked tasks)
allowed-tools: Read, Bash
---

Read `.claude/agent-tracker/state.json` and print a compact human-readable status:

- session_goal
- tasks: id | lead | status | verdict (truncated)
- tunnel_validated
- last_commit

If history exists, show the last 3 archived sessions from `.claude/agent-tracker/history/`.
``````````
<!-- /AURORA_EXPORT -->

### Export : `AuroraIA/.claude/commands/aurora-tracker-query.md`

<!-- AURORA_EXPORT {"repo": "AuroraIA", "path": ".claude/commands/aurora-tracker-query.md", "final_newline": true} -->
``````````markdown
---
description: Query tracker dispatches by run_id / lead / status / since (closes the audit chain)
allowed-tools: Bash
---

Show every dispatch that touched a given run_id (pipeline + every rescue stage):

```bash
python .claude/hooks/tracker_query.py --run-id cat5_jellopus_mesh --pretty
```

Find all blocked dispatches under a specific lead since a date:

```bash
python .claude/hooks/tracker_query.py --lead 3d-quality-rescuer --status blocked --since 2026-04-30T00:00:00Z --pretty
```

JSON output (for piping):

```bash
python .claude/hooks/tracker_query.py --run-id cat5 --limit 20
```

Or via bridge endpoint:

```bash
curl -sS "http://127.0.0.1:3001/api/agents/dispatches?run_id=cat5_jellopus_mesh&limit=10" | python -m json.tool
```

Walks `state.json` + `history/tasks-*.json`, applies AND-semantics across filters, returns newest-first.

The `--run-id` filter matches both `metadata.run_id` (set by `tracker_helper`) **and** any occurrence in `brief` (catches older entries that pre-date the metadata field).

Schema: `aurora.tracker_query.v1`.
``````````
<!-- /AURORA_EXPORT -->

### Export : `AuroraIA/.claude/commands/aurora-validate.md`

<!-- AURORA_EXPORT {"repo": "AuroraIA", "path": ".claude/commands/aurora-validate.md", "final_newline": true} -->
``````````markdown
---
description: Lint the Aurora agent system — frontmatter, model pin, state.json coherence, KNOWN_AGENTS sync
allowed-tools: Bash
---

Run the agent system linter and report:

```bash
python .claude/hooks/validate_agents.py
```

The script verifies:
1. Every `.claude/agents/<name>.md` has valid YAML frontmatter with `name`, `description`, `model`
2. Frontmatter `name` matches filename
3. Every agent has `model: claude-opus-4-7`
4. `state.json` agents and `.md` files are 1:1
5. `KNOWN_AGENTS` in `track_agent_dispatch.py` matches the file set

Returns OK or a numbered list of issues.
``````````
<!-- /AURORA_EXPORT -->

### Export : `AuroraIA/.claude/commands/aurora-watchdog.md`

<!-- AURORA_EXPORT {"repo": "AuroraIA", "path": ".claude/commands/aurora-watchdog.md", "final_newline": true} -->
``````````markdown
---
description: Consolidated ops view — tracker health + recent dispatches + rescue trend + top runs
allowed-tools: Bash
---

```bash
python .claude/hooks/aurora_watchdog.py --pretty
```

Tune the surface:

```bash
python .claude/hooks/aurora_watchdog.py --pretty --stale-min 60 --recent 8 --top 5
```

JSON output (for piping):

```bash
python .claude/hooks/aurora_watchdog.py
```

Bundles four read-only probes into one terminal screen:

1. **Tracker health** — `in_progress` / stale tasks (older than `--stale-min`)
2. **Recent dispatches** — last `--recent` entries with status, lead, verdict
3. **Rescue trend** — promote rate, mean delta, axis lifts
4. **Top runs** — best `--top` runs by final score with progression

All read-only, ~200ms total. The dashboard remains the durable visual; this is the CLI summary for shells & tunnels.

Schema: `aurora.watchdog.v1`.
``````````
<!-- /AURORA_EXPORT -->

### Export : `AuroraIA/application/python-services/cyber/CLAUDE.md`

<!-- AURORA_EXPORT {"repo": "AuroraIA", "path": "application/python-services/cyber/CLAUDE.md", "final_newline": true} -->
``````````markdown
# Cyber Python ops — owned by `cyber-pyops-keeper`

When editing files in this directory, `cyber-pyops-keeper`'s rules apply. Be paranoid.

## Hard rules

- `_safety.py` is the **single gate**. Every public op imports it and calls `validate(...)` BEFORE any read/write/network. No exceptions.
- **Path allow-list**: workspace `application/` only. Adding a new path = written justification in the diff.
- **Time caps**: ops MUST exit cleanly when their timeout expires — no infinite loops.
- **Size caps**: file reads/writes have a max-bytes cap in `_safety.py`. Bumping requires proving the cap is still safe.
- **No active exploitation.** Defensive/educational only — network ops to user's own targets, password ops to user's own hashes.
- **No silent fallback** if `_safety.validate` fails — raise a clear exception that the lab UI surfaces.

See `.claude/agents/cyber-lead.md` and `.claude/agents/cyber-pyops-keeper.md` for the full lead spec.
``````````
<!-- /AURORA_EXPORT -->

### Export : `AuroraIA/application/src/services/cyber/CLAUDE.md`

<!-- AURORA_EXPORT {"repo": "AuroraIA", "path": "application/src/services/cyber/CLAUDE.md", "final_newline": true} -->
``````````markdown
# Cyber TS services — owned by `cyber-lead` / `cyber-lab-builder`

When editing files in this directory, the `cyber-lab-builder` sub-agent rules apply.

## Hard rules

- `pythonClient.ts` is the **only** place that calls the Python ops in `application/python-services/cyber/`. Don't add raw `fetch('/api/cyber/...')` in lab views — go through this module.
- `ctfStore.ts` schema is versioned. Bumping = migration, not wipe (users have solves persisted locally).
- Long-running ops (hash brute, password analyze, network scan) MUST report progress to the lab UI — block freezes.
- **Defensive/educational only.** No active exploitation tooling.

See `.claude/agents/cyber-lead.md` and `.claude/agents/cyber-lab-builder.md` for the full lead spec.
``````````
<!-- /AURORA_EXPORT -->

### Export : `AuroraIA/application/src/services/learning/CLAUDE.md`

<!-- AURORA_EXPORT {"repo": "AuroraIA", "path": "application/src/services/learning/CLAUDE.md", "final_newline": true} -->
``````````markdown
# Learning sub-services — owned by `learning-lead`

When editing files in this directory, `learning-lead` (and its sub-agents `learning-quiz-verifier` / `learning-bac-curator`) rules apply.

## Hard rules

- llama4:scout is **Meta**, not Qwen3 — never inject `/no_think` tokens (no-op for Meta).
- `quiz_verify` mode: after generation, re-prompt the model with questions+answers and ask it to flag wrong ones. Replace flagged answers before display.
- ClarificationDialog must be a real popup, not `throw new Error(question)`.
- BAC curriculum coverage is FR-specific (Maths, PC, SVT, HG, Philo, LV1/LV2, Spécialités).
- Mind map deck format: nested JSON, max depth 4 (UI breaks beyond).
- Lab views (LabPhysics, LabChemistry, LabAstronomy, LabElectronics) consume `simulator-lead` services — don't import physics directly, go through `application/src/services/simulator/`.

See `.claude/agents/learning-lead.md` for the full lead spec.
``````````
<!-- /AURORA_EXPORT -->

### Export : `AuroraIA/application/src/services/simulator/CLAUDE.md`

<!-- AURORA_EXPORT {"repo": "AuroraIA", "path": "application/src/services/simulator/CLAUDE.md", "final_newline": true} -->
``````````markdown
# Simulator services — owned by `simulator-lead`

When editing files in this directory, `simulator-physics-engine` (engine files) or `simulator-scene-io` (IO + store + types) rules apply.

## Hard rules

- **Pure compute layer.** No DOM imports, no Three.js imports. The view layer renders.
- **Determinism**: same seed + same scene → same trajectory. No `Math.random()` outside seeded RNG. No `Date.now()` in tick.
- **Fixed dt** integration (1/60 default). Don't use frame-time as dt — sim explodes on lag.
- **`load(save(scene))` round-trip** must deep-equal `scene`. Adding a field = update types + defaults + sceneIO + migration.
- **Schema versioning** in saved scenes. Bumping requires migration in `sceneIO`, not a wipe.
- **Particle pool** in `defaults.ts` — reuse, never allocate per frame.
- **Reaction rules** declarative pairs `(reactants, products, rate)` only — no hardcoded side effects.

See `.claude/agents/simulator-lead.md` for the full lead spec.
``````````
<!-- /AURORA_EXPORT -->

### Export : `AuroraIA/extension_chrome/CLAUDE.md`

<!-- AURORA_EXPORT {"repo": "AuroraIA", "path": "extension_chrome/CLAUDE.md", "final_newline": true} -->
``````````markdown
# Aurora-Connect Chrome extension — owned by `cowork-connector-keeper`

When editing files in this directory, `cowork-connector-keeper` rules apply.

## Hard rules

- **Manifest v3**. Service workers, not background pages. No MV2 APIs.
- The handshake message format with `auroraExtensionBridge.ts` (in `application/src/services/`) is fixed — extension and bridge agree on it. Don't break either side.
- DOM selectors in content scripts are fragile — when adding/updating, verify against a current page render.
- Permissions in `manifest.json` are scoped to known hosts. Don't add `<all_urls>` without justification.

See `.claude/agents/cowork-lead.md` and `.claude/agents/cowork-connector-keeper.md` for the full lead spec.
``````````
<!-- /AURORA_EXPORT -->

### Export : `AuroraIA/README.md`

<!-- AURORA_EXPORT {"repo": "AuroraIA", "path": "README.md"} -->
``````````markdown
# AuroraIA (juan of bike IA)

Studio d'IA **local** : une seule interface pour discuter, coder, générer des images et de la 3D, et utiliser la voix, sur ta propre machine, sans dépendre du cloud. L'application existe en version native (Tauri), en version web (via tunnel) et en terminal (CLI). La documentation est rédigée en français.

> **État du projet : jeune, en beta, maintenu par une seule personne.** Développé et testé surtout sous Linux (scripts Windows fournis). Les moteurs d'image et de 3D demandent une carte NVIDIA ; le développement se fait sur une RTX 5070 Ti de 16 Go, les besoins minimaux n'ont pas été mesurés.

## Les trois dépôts

Le projet est découpé en trois dépôts. C'est un seul et même projet.

| Dépôt | Rôle |
|---|---|
| **juan-of-bike-ia-linux** (celui-ci) | Application, serveur (« bridge »), missions, serveurs MCP |
| [aurora-remote-cli](https://github.com/juancodepyandc/aurora-remote-cli) | Client terminal `jobia` (local ou distant), paquet `jobia-cli` |
| [aurora-live](https://github.com/juancodepyandc/aurora-live) | Publie l'état et l'adresse du tunnel (pas de moteur) |

## Ce que contient ce dépôt

- `application/` : interface React + Vite + Three.js, enveloppe native Tauri, serveur bridge et services Python (reconnaissance vocale `faster-whisper`, synthèse `Kokoro`, génération d'image et de 3D).
- `agi_core/` : système de missions avec journal durable, checkpoints et reprise après arrêt.
- `mcp/` : serveurs MCP par domaine (`3d`, `business`, `cloud`, `code`, `core`, `cowork`, `cyber`, `image`, `learning`, `video`, `voice`).
- `interface/extension/extension_chrome/` : extension de navigateur de connexion.
- `auto_rl/`, `scripts/kaggle_sync/`, `notebooks/` : boucle d'entraînement et d'évaluation.
- `tests_agi/`, `tests_auto_rl/` : tests Python (CI sur Ubuntu, Windows et macOS, Python 3.10 et 3.13).

Les poids de modèles ne sont pas dans le dépôt. Chaque modèle (LLM via Ollama, FLUX.2, TRELLIS.2, etc.) a **sa propre licence**, à vérifier avant tout usage.

## Démarrage rapide

Prérequis : Python 3, Node.js, [Ollama](https://ollama.com), et pour l'image/3D un ComfyUI et une carte NVIDIA.

```bash
# dépendances des services Python
pip install -r application/python-services/requirements.txt

# lancer l'ensemble (Linux)
./start-aurora.sh            # Windows : scripts\ops\start-aurora.bat

# ou, depuis la racine, en développement
npm run dev                  # application native (Tauri)
npm run dev:web              # interface web seule (Vite)
npm run build                # build web
npm run tauri:build          # build natif
```

Ports utilisés par défaut : bridge `3001`, daemon de missions `3002`, Ollama `11434`, ComfyUI `8188`.

## CLI (`jobia`)

Le CLI est dans le dépôt [aurora-remote-cli](https://github.com/juancodepyandc/aurora-remote-cli) (Python ≥ 3.10).

```bash
git clone https://github.com/juancodepyandc/aurora-remote-cli
cd aurora-remote-cli && ./install.sh
jobia                                          # interface plein écran
jobia connect --server https://ADRESSE_DU_SERVEUR
jobia doctor --remote --json
jobia mission "Inspecte ce projet et prépare un plan"
jobia missions list | status ID | watch ID | stop ID | resume ID
```

## Tests

```bash
python -m pytest tests_agi tests_auto_rl -q    # tests Python
npm --prefix application run test:fx           # tests d'interface
npm --prefix application run typecheck         # types TypeScript
```

## Documentation

- [`ARCHITECTURE_MAITRE.md`](ARCHITECTURE_MAITRE.md) : document maître (architecture, routes, missions, CLI, tunnel, priorités d'amélioration).
- [`AGENTS.md`](AGENTS.md) : règles de travail du dépôt.
- Vérifier que le document maître est à jour : `python3 scripts/documentation/doc_master.py --check-code`.

## Sécurité

Le bridge peut exposer des fichiers, des commandes et des moteurs. L'audit complet des routes (authentification, origine, exposition du tunnel) est **en cours** et décrit dans la section « Constats et priorités » du document maître. **N'ouvre pas le tunnel à des tiers** tant que ce chantier n'est pas terminé. Pour signaler un problème, ouvre une issue sans y mettre de secret.

## Branches

- `main` : branche de référence.
- `claude/*` : branches de travail, déjà intégrées à `main`.
- `bolt*`, `perf/aurora-cowork-bubble-memo-*` : essais d'optimisation du rendu du chat (mémoïsation de `ChatBubble` et `ReactMarkdown`), en partie intégrés à `main`, à nettoyer.
- `feature/enforce-think-blocks-*` : test d'obligation de blocs `<think>` pour la génération de code, non fusionné.

## Contribuer

Les issues et les pull requests sont les bienvenues, en français ou en anglais. Lis d'abord `ARCHITECTURE_MAITRE.md` et `AGENTS.md`, et mets à jour le document maître quand une architecture ou un contrat change.

## Licence

Code original : [MIT](LICENSE).

Composants tiers, qui gardent leur propre licence :

- `application/engineering_viewer_assets/` : three.js, MIT.
- `application/python-services/_hy3dpaint/` : Tencent Hunyuan 3D 2.1 Community License (non OSI ; le texte précise qu'elle ne s'applique pas dans l'UE, au Royaume-Uni et en Corée du Sud).
``````````
<!-- /AURORA_EXPORT -->

### Export : `AuroraIA/AGENT_SYSTEM.md`

<!-- AURORA_EXPORT {"repo": "AuroraIA", "path": "AGENT_SYSTEM.md"} -->
``````````markdown
# Système d’agents Aurora

Lire [le document maître, section Agents](ARCHITECTURE_MAITRE.md#agents), puis les définitions exportables dans son annexe.

Le relevé du 24 septembre 2026 compte 39 fichiers d’agents. Le tracker et les anciens compteurs ne sont pas encore cohérents ; ce point est documenté, pas masqué par une annonce de validation.

Ce fichier est une redirection de compatibilité pour les lecteurs existants. Modifier le bloc correspondant dans ARCHITECTURE_MAITRE.md.
``````````
<!-- /AURORA_EXPORT -->

### Export : `AuroraIA/.claude/agents/README.md`

<!-- AURORA_EXPORT {"repo": "AuroraIA", "path": ".claude/agents/README.md"} -->
``````````markdown
# Référence des agents Aurora

L’architecture, les règles de dispatch, les constats et les définitions complètes sont centralisés dans [ARCHITECTURE_MAITRE.md](../../ARCHITECTURE_MAITRE.md#agents).

Les instructions de chaque agent et commande sont exportées depuis ce maître. Consulter le rôle concerné ; ne pas exécuter toute l’annexe.
``````````
<!-- /AURORA_EXPORT -->

### Export : `AuroraIA/.claude/agents/EXAMPLES.md`

<!-- AURORA_EXPORT {"repo": "AuroraIA", "path": ".claude/agents/EXAMPLES.md"} -->
``````````markdown
# Référence des agents Aurora

L’architecture, les règles de dispatch, les constats et les définitions complètes sont centralisés dans [ARCHITECTURE_MAITRE.md](../../ARCHITECTURE_MAITRE.md#agents).

Les instructions de chaque agent et commande sont exportées depuis ce maître. Consulter le rôle concerné ; ne pas exécuter toute l’annexe.
``````````
<!-- /AURORA_EXPORT -->

### Export : `AuroraIA/application/public/aurora-api.md`

<!-- AURORA_EXPORT {"repo": "AuroraIA", "path": "application/public/aurora-api.md"} -->
``````````markdown
# Aurora : repères de l’API

Cette page est un export public de compatibilité du document ARCHITECTURE_MAITRE.md, conservé à la racine du dépôt AuroraIA. Elle ne contient pas de clé ni de données privées.

## Services

Le bridge HTTP (Flask) écoute sur le port 3001 et est le point d’entrée de l’application. Il relaie les traitements vers Ollama (11434), ComfyUI (8188), les services Python et le daemon de missions (bus local 3002). Le client distant ne doit jamais substituer son propre localhost à l’adresse du serveur ; seule l’adresse fournie par le bridge ou le tunnel est valable.

## Authentification

Les routes `/api/cli/*` exigent une clé Bearer **déjà autorisée** par le bridge. Enregistrer un appareil ne crée pas une autorisation.

- `POST /api/cli/register` — enregistre un appareil (`device_name`, `client_key`) avec une clé déjà autorisée.
- `POST /api/cli/auth` — confirme la session et renvoie la version, le libellé de la clé et les niveaux de permissions disponibles.
- `GET /api/cli/version` — version exposée par le serveur.

Ne pas confondre la réponse d’une route avec une preuve de fonctionnement des moteurs.

## État et diagnostic

- `GET /api/cli/status` : bridge, Ollama, ComfyUI, matériel (GPU, VRAM, RAM, OS), modèles présents, agents officiels et dynamiques, skills, MCP et connexions de service actives.
- `GET /api/cli/doctor` : contrôles réseau, authentification, Ollama, ComfyUI, GPU, tunnel, streaming, permissions, MCP, skills et version.

Un statut positif ne prouve pas qu’une génération entière fonctionne : vérifier le daemon, le bus et le transport d’événements. Plusieurs contrôles du `doctor` sont déclaratifs ; une preuve fonctionnelle exige un flux réel de bout en bout.

## Sessions, chat et workspace

Les sessions sont persistées en JSON sous `$XDG_DATA_HOME/aurora/` :

- `POST /api/cli/session/create`, `GET /api/cli/session/list`, `GET /api/cli/session/<session_id>` et `POST /api/cli/session/<session_id>/resume`, `DELETE /api/cli/session/<session_id>`.
- `POST /api/cli/chat` : chat streamé en SSE vers Ollama (modèle par défaut du serveur, contexte skills/MCP/connexions injecté, enregistrement en session si fourni).
- `GET /api/cli/workspace`, `POST /api/cli/workspace` : lire ou choisir le répertoire de travail sur le serveur.

## Permissions

Quatre niveaux déclarés — `SAFE`, `STANDARD`, `AUTONOMOUS`, `FULL` — chacun avec une grille de capacités (lecture/écriture/suppression de fichiers, exécution de commandes, installation, accès réseau, navigateur, sous-agents, ressources système). `GET /api/cli/permissions` renvoie les grilles ; `POST /api/cli/permissions` applique un niveau à une session. Ces niveaux sont un contrat à faire respecter, pas la preuve que chaque point d’exécution les applique déjà.

## Agents, MCP, skills et connexions

- `GET /api/cli/agents/official` puis `POST /api/cli/agents/official/<name>/disable` ou `/enable` : agents officiels, activation/désactivation seule.
- `GET /api/cli/agents/dynamic/list`, `POST .../create`, `GET .../<agent_id>`, `POST .../<agent_id>/modify`, `DELETE .../<agent_id>`, `POST .../<agent_id>/save` : agents dynamiques temporaires ou sauvegardés.
- `GET /api/cli/mcp/list`, `GET /api/cli/mcp/tools`, `POST /api/cli/mcp/call` : serveurs MCP découverts, outillage et appels.
- `GET /api/cli/skills/list`, `POST .../read`, `POST .../create`, `POST .../discover` : skills par niveau (projet, utilisateur, global).
- `GET /api/cli/connections/list` (identifiants masqués), `POST .../add`, `POST .../remove`, `POST .../test` : test réel implémenté pour GitHub et Hugging Face, stockage simple pour les autres services.
- `GET /api/cli/tools` et `GET /api/cli/models` : outils natifs et MCP, inventaire des modèles Ollama.

## Missions

- `POST /api/cli/mission/start` : accepte une mission (champ `request` requis, options `workspace`, `permissions`, `model`, `session_id`, `history`), renvoie `mission_id`. L'en-tête `Idempotency-Key` ou le champ `idempotency_key` permet de retrouver la même acceptation, même après redémarrage. La demande est enregistrée dans SQLite avant envoi IPC ; si l'envoi au daemon échoue, la réponse est `503` avec `mission_id` et la demande conservée pour une reprise explicite.
- `GET /api/cli/missions` : missions conservées dans le journal durable.
- `GET /api/cli/mission/<mission_id>/status` : état court (statut, étapes, fichiers changés, erreurs).
- `POST /api/cli/mission/<mission_id>/resume` : reprend le même objectif depuis son checkpoint ; accepte un modèle explicitement choisi. Une action interrompue reste de résultat inconnu et demande une inspection avant rejeu.
- `POST /api/cli/mission/<mission_id>/stop` : demande d’arrêt (`202`).
- `POST /api/cli/mission/<mission_id>/input` : entrée interactive non prise en charge (`400`) ; ne pas envoyer de credentials à une mission.

## Flux SSE des missions

Les événements du journal portent un `id:` numérique croissant. Le client reprend avec `Last-Event-ID`. Le serveur rejette un curseur invalide (`400`), un curseur dépassant l’historique (`409`) et rejoue les événements depuis le curseur demandé. Les `heartbeat` sans identifiant maintiennent la connexion ; les en-têtes désactivent le buffering demandé aux proxies. Le vrai trajet public reste à valider.

Types du moteur de mission : `step_start`, `heartbeat`, `token`, `plan`, `tool_start`, `tool_result`, `command_output`, `model_metrics`, `completion_observation`, `completion_output_check`, `review_recheck`, `review_result`, `worker_complete`, `file_transfer`, `mission_resumed`, `mission_interrupted`, `error` et `mission_complete`. Les événements terminaux sont `mission_complete`, `error` et `mission_interrupted` ; le dernier permet une reprise explicite.

L'historique est conservé dans SQLite ; le bridge peut rejouer le flux après redémarrage. Un bail exclusif désigne l'exécutant et les checkpoints gardent l'objectif et les observations. La reconnexion SSE concerne les flux GET ; une acceptation POST incertaine peut être réessayée explicitement avec son payload et sa clé d'idempotence inchangés. Le client ignore les événements dupliqués, refuse un trou de séquence et ne confond pas fin du flux et réussite de la mission. Sur `*.trycloudflare.com`, il utilise les réponses JSON finies de `GET /api/cli/mission/<mission_id>/events`, avec le même curseur durable et une attente serveur de 20 secondes au maximum ; le reste des serveurs conserve SSE.

## Artefacts

Un fichier produit sur le serveur est publié par `application/cli_artifacts.py` : instantané par blocs de 1 Mio sous `$XDG_DATA_HOME/aurora/artifacts`, calcul de la taille et du SHA-256, écriture d’un `.part`, renommage atomique en `.bin`, puis descripteur `{filename, size, sha256, url, mission_id}`. `GET /api/cli/artifacts/<token>` sert le fichier avec un ETag (SHA-256) et la gestion conditionnelle. Un fichier créé sur le serveur doit être transféré et vérifié pour être livré.

## Erreurs et validation

Distinguer tâche terminée, sortie partielle, validation technique et conformité à la demande. Un résultat incomplet, un `.part` ou un hash divergent ne doit jamais être annoncé comme livré. Les droits d’accès et contrats des autres familles de routes doivent être vérifiés séparément.

## Référence de développement

Le maître répertorie les blueprints, chemins de routes et handlers, précise la parité natif/web/CLI et les contrats restant à unifier. Cette page n’est pas un schéma OpenAPI ni une liste exhaustive de payloads.
``````````
<!-- /AURORA_EXPORT -->

### Export : `aurora-remote-cli/README.md`

<!-- AURORA_EXPORT {"repo": "aurora-remote-cli", "path": "README.md"} -->
``````````markdown
# JOBIA — CLI local et distant

Python ≥ 3.10. Référence du serveur : [document maître Aurora](../AuroraIA/ARCHITECTURE_MAITRE.md#cli). Les moteurs ont leurs propres contraintes ; leur disponibilité sur tous les OS n'est pas garantie.

```bash
git pull --ff-only
./install.sh
jobia
```

Sous Windows : `.venv\Scripts\python.exe` et `.venv\Scripts\jobia.exe`. `install.sh` / `install.ps1` utilisent le même installateur Python. `jobia`, `jbia` et `aurora` exposent le même client.

Interface Aurora : `jobia` ou `jobia ui` ouvre l'interface plein écran ; un pipe affiche le tableau d'accueil. Conversation, plan, critères, preuves, fichiers reçus et journal suivent les événements réels. F2 thème, F3 modèle, F4 vue, F5 diagnostic, Ctrl+C arrêt, Ctrl+Q sortie. `jobia ui --text` conserve le parcours linéaire. Huit thèmes déclaratifs : `otter` (défaut), `jobia`, `abyss`, `plain`, `phosphor`, `brutal`, `glacier`, `synthwave`. Options globales : `--theme`, `--color auto|always|never`, `--animation auto|full|reduced|none`.

Le panneau « Activité observée » reste visible sur les petits terminaux : étapes horodatées à réception, outils, preuves et fichiers. La sortie reçue s'affiche pendant l'exécution, sans être présentée comme un résultat confirmé. Après 15 secondes sans avancée, une alerte distingue une connexion vivante d'une absence de nouvelles ; un heartbeat ne prouve pas que le moteur travaille. Le texte et le journal sont rafraîchis par lots, avec un aperçu limité aux 16 000 derniers caractères.

```bash
jobia --theme jobia --animation reduced preview jobia
jobia connect --server https://ADRESSE_DU_SERVEUR
jobia doctor --remote --json
jobia mission "Inspecte ce projet et prépare un plan"
```

`mission` exécute une tâche sur le serveur (ou en local via `--host local` / repli avant acceptation avec `find_files`, `search_code`, `git_status`, `list_skills`, `read_skill`, `revise_plan`) ; `run` pilote une boucle locale d'amélioration. Une erreur de mission produit un code de sortie non nul. Les fichiers reçus sont contrôlés par taille et SHA-256. Le journal du serveur survit au redémarrage du bridge. `jobia missions list`, `jobia missions status ID`, `jobia missions stop ID`, `jobia missions local`, `jobia missions watch ID` et `jobia missions resume ID [--model ...]` permettent de retrouver, inspecter, arrêter, suivre et reprendre le même objectif. `jobia agents list|enable|disable|inspect|create|delete`, `jobia mcp list|tools|call` et `jobia skills list|read|create|discover` pilotent le registre d'agents, les outils MCP et les skills du bridge. Dans l'interface : `/attach ID`, `/resume ID`, `/retry` pour une acceptation incertaine avec la même clé d'idempotence. Une action de résultat inconnu doit être inspectée avant rejeu.

`/clear` remet l'interface à zéro et efface les conversations locales du dossier courant. Depuis le terminal, `jobia clear` fait le même nettoyage et `jobia clear --all` inclut tous les dossiers. Les archives sont déplacées dans une sauvegarde locale dont le chemin est affiché ; les missions distantes, les fichiers produits et la configuration restent conservés. `/new` ouvre simplement une nouvelle conversation en gardant les précédentes. Après un nettoyage depuis un autre terminal, redémarre les interfaces déjà ouvertes.

Configuration privée selon les conventions de l'OS, surcharges `JOBIA_CONFIG_DIR` / `JOBIA_DATA_DIR`, migration des anciennes configurations Aurora sans écrasement. Adresse : argument, `JOBIA_SERVER_URL`, `AURORA_SERVER_URL`, configuration ; clé : `JOBIA_API_KEY`, `AURORA_API_KEY`, configuration. Sans autorisation mémorisée, `jobia connect` affiche un code court à saisir dans la fenêtre du PC. L’autorisation reçue est mémorisée automatiquement, jamais affichée ; aucune clé à obtenir manuellement. Les anciennes clés autorisées restent compatibles et ne doivent pas être publiées.

`doctor` contrôle le client local ; `doctor --remote` vérifie aussi le daemon et sa capacité à accepter une mission. Un contrôle positif ne prouve pas la qualité d'une génération ou le trajet SSE public. La readiness des moteurs est distincte de leur simple présence sur disque.

Le serveur conserve l'objectif original, découvre les scripts des modules, mène des expériences, charge les skills, crée des rôles persistants et exécute des tâches de workers avec concurrence configurable. Après une modification, une fin de mission nécessite des contrôles concrets ; une revue LLM de la couverture complète ces mesures sans les remplacer. Ollama utilise ses options natives ou `AURORA_MODEL_OPTIONS` explicite, et les durées/débits viennent du moteur. Les permissions directes sont contrôlées ; les commandes autorisées utilisent encore le shell de l'hôte sans sandbox OS. Aucun comportement AGI ni absence universelle de bugs n'est établi.

Ce README est un export de compatibilité du maître.

`./install.sh` installe aussi le renderer natif compilé sur GitHub, avec contrôle SHA-256 et version, sans Cargo sur le Mac. `jobia` ouvre directement l'accueil, y compris avec une mission conservée : les avis de reprise restent visibles sous le dessin, sans relancer le travail. Otter est le thème par défaut ; un autre choix enregistré reste respecté. Aucun choix de renderer, commande de thème ou export de variable n'est requis pour démarrer. `/home` retrouve l'accueil sans effacer l'historique. Le moteur reste Python ; le repli `jobia ui --renderer python` fonctionne sans binaire natif. Voir [installation et tests](docs/CLI.md), [thèmes](docs/THEMES.md), [design et mesures](docs/DESIGN.md), [protocole](docs/PROTOCOL.md). Ces documents concernent le CLI ; les moteurs restent régis par le document maître.

MCP (1.5.4) : `jobia mcp catalog SERVEUR --kind tools`, `resources SERVEUR`, `prompts SERVEUR`, `read SERVEUR URI`, `prompt SERVEUR NOM --json-args '{"argument":"texte"}'` et `close SERVEUR`. `jobia mcp call SERVEUR OUTIL --json-args '{}' --timeout 120` affiche la réponse réelle. Une configuration `persistent: true` conserve l’état du processus serveur entre les appels ; fermer explicitement après avoir inspecté une action de résultat inconnu. Les missions locales disposent des mêmes catalogues et ne rejouent pas automatiquement un appel dont la réponse a été perdue. Ces commandes exigent un bridge connecté et des permissions d’exécution.

Preuves JSON (1.5.5) : les missions locales disposent de `verify_json_evidence`. Des pointeurs relient les champs du fichier sauvegardé aux reçus réussis de la même mission, avec égalité typée ou inclusion textuelle et décodage JSON explicite. Une contre-vérification échouée retire le crédit du critère. Ce contrôle couvre seulement les liaisons fournies : il ne garantit ni la vérité externe, ni la fraîcheur, ni la couverture entière de la demande. Les missions distantes utilisent `verify(kind="json_evidence")` du serveur compatible.

La version 1.5.6 précise les erreurs de pointeurs JSON : `/field` et `/items/0`, depuis le reçu complet ; la notation pointée ou à crochets est refusée. Un champ absent indique les clés disponibles, sans afficher leurs valeurs.

La version 1.5.7 demande aussi au décodage structuré une racine vide ou un préfixe `/`, avec une forme de schéma testée sur le moteur local. Le vérificateur contrôle encore la syntaxe complète et le contenu des reçus : un préfixe correct ne prouve pas que le chemin ou la donnée sont justes.

Preuves consultables (1.6.0) : `jobia missions evidence ID --tool browser_action` liste les reçus conservés ; `--evidence-id RECU --pointer /result` lit un reçu et ses vrais chemins JSON. Filtre, `--offset` et `--limit` permettent de parcourir le journal sans relancer les outils. Les missions disposent aussi de `inspect_evidence`, y compris en SAFE. Ces données sont historiques et bornées ; leurs troncatures sont explicites. Les vérifications doivent citer le reçu d’origine. Lors d’une reprise, le terminal affiche désormais le contexte retenu par le serveur, ou son absence de métadonnées, au lieu de présenter les défauts du client comme appliqués.

Références observées (1.6.1) : les schémas des missions locales utilisent les vrais identifiants des reçus conservés. `verify_json_evidence` accepte des `expressions` facultatives, dont `len(data["items"]) == 2` pour une quantité demandée. Seul cet intrinsèque JSON est admis comme appel ; les liaisons doivent encore vérifier chaque élément et leur distinction si elle est exigée. Les missions distantes bénéficient des vues de reçus et du contrôleur corrigé sur un serveur compatible ; ces contrôles ne garantissent pas à eux seuls la réussite d’une mission entière.
``````````
<!-- /AURORA_EXPORT -->

### Export : `aurora-remote-cli/AGENTS.md`

<!-- AURORA_EXPORT {"repo": "aurora-remote-cli", "path": "AGENTS.md"} -->
``````````markdown
# Lire le document maître Aurora

Commence par [../AuroraIA/ARCHITECTURE_MAITRE.md](../AuroraIA/ARCHITECTURE_MAITRE.md), puis [les règles communes](../AuroraIA/AGENTS.md).

Le maître centralise les architectures, contrats, limites, preuves et améliorations. Pour comprendre l’ensemble, ne relis pas tout le code ; pour un correctif précis, vérifie les sources concernées et les tests. Distingue toujours observation, test, historique et proposition.

Si le dépôt AuroraIA voisin manque, demander le document maître ou le retrouver dans l’espace de travail ; ne pas inventer son contenu. Ne publie pas, ne lance pas le watcher de publication et ne réécris pas de configuration de secrets pour une simple analyse.

Ce fichier est un export de compatibilité depuis le maître, pas une documentation indépendante.
``````````
<!-- /AURORA_EXPORT -->

### Export : `aurora-live/AGENTS.md`

<!-- AURORA_EXPORT {"repo": "aurora-live", "path": "AGENTS.md"} -->
``````````markdown
# Lire le document maître Aurora

Commence par [../AuroraIA/ARCHITECTURE_MAITRE.md](../AuroraIA/ARCHITECTURE_MAITRE.md), puis [les règles communes](../AuroraIA/AGENTS.md).

Le maître centralise les architectures, contrats, limites, preuves et améliorations. Pour comprendre l’ensemble, ne relis pas tout le code ; pour un correctif précis, vérifie les sources concernées et les tests. Distingue toujours observation, test, historique et proposition.

Si le dépôt AuroraIA voisin manque, demander le document maître ou le retrouver dans l’espace de travail ; ne pas inventer son contenu. Ne publie pas, ne lance pas le watcher de publication et ne réécris pas de configuration de secrets pour une simple analyse.

Ce fichier est un export de compatibilité depuis le maître, pas une documentation indépendante.
``````````
<!-- /AURORA_EXPORT -->

### Export : `aurora-live/README.md`

<!-- AURORA_EXPORT {"repo": "aurora-live", "path": "README.md", "preserve_live_status": true} -->
``````````markdown
# Aurora — état du serveur

<!--STATUS-->
État à actualiser par le script de publication du serveur.
<!--/STATUS-->

`tunnel.txt` contient l’adresse publiée pour la découverte du serveur. Une adresse présente ne suffit pas à prouver la disponibilité de tous les moteurs ou des missions.

La documentation est centralisée dans le dépôt AuroraIA : [document maître, installation à dépôts voisins](../AuroraIA/ARCHITECTURE_MAITRE.md#tunnel). Ce dépôt ne contient ni modèle, ni clé d’accès, ni moteur d’inférence.

Le bloc d’état est entretenu par l’automatisation existante. Le reste de ce README est un export de compatibilité du maître.
``````````
<!-- /AURORA_EXPORT -->

<!-- AURORA_EXPORTS_END -->
