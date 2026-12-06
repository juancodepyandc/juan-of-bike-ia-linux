#!/usr/bin/env bash
# Verrou des calculs lourds du poste (mémoire vive ET carte graphique), partagé par tous les fils.
#
# Pourquoi (05/12/2026) : le PC de Juan (30,5 Go de mémoire vive, carte de 16 Go) a gelé quand plusieurs fils
# lourds tournaient en même temps (HY-Motion sur le processeur, Ollama déchargé sur le processeur, rejeux de la loi
# de visibilité). Règle : UN SEUL calcul lourd à la fois, sur la carte comme en mémoire vive.
#
# Le plafond n'est qu'un GARDE-FOU CONTRE LE GEL, jamais une limite de qualité (Juan, 05/12/2026 : « va au max ») :
# comme un seul calcul lourd tourne à la fois, il a droit à toute la machine. Aucun appelant n'abaisse la taille d'un
# modèle, une résolution ou un déchargement pour tenir dans un plafond : il déclare la mémoire qu'il lui faut.
#
# Ce que fait ce script, dans l'ordre :
#   1. prend le verrou commun (flock, le fichier historique de la carte, pour que les anciens appels
#      `flock .../carte.verrou` restent exclusifs avec celui-ci) ; attend sinon, jusqu'à --attente secondes ;
#   2. verrou tenu, vérifie que la mémoire vive disponible (MemAvailable) moins la garde couvre le MINIMUM déclaré
#      (--ram) et que la carte a la mémoire libre demandée (--carte, toute la carte par défaut) ; sinon RELÂCHE le
#      verrou, attend et recommence (même limite) : un calcul qui attend ne bloque pas ceux qui tiennent dans le reste ;
#   3. lance la commande sous `systemd-run --user --scope -p MemoryMax=<tout le disponible moins la garde>
#      -p MemorySwapMax=0` : le calcul a toute la mémoire libre du poste, déchargement (offload) de ses propres
#      modèles compris ; au-delà, le noyau le tue au lieu de faire geler le poste. L'échange reste coupé pour lui :
#      au gel du 05/12 (20 h 59) le journal montrait 14 Gio d'échange occupés dès 20 h 10 (Ollama, free_swap
#      50 Gio sur 64) puis une pression mémoire continue de 20 h 53 au gel, sans aucun processus tué : le poste
#      échangeait au lieu de tuer ;
#   4. sert les demandes dans leur ORDRE D'ARRIVÉE (tickets, voir plus bas), les anciennes demandes sans ticket d'abord ;
#   5. écrit dans le journal qui tient le verrou, depuis quand, avec quel minimum, quel plafond, et la fin.
#
# Un minimum plus grand que la mémoire totale moins la garde (ou que la carte) est refusé tout de suite (code 3) :
# attendre ne le rendrait jamais possible.
#
# Usage (appel par défaut : toute la machine) :
#   scripts/verrou_lourd.sh --nom "trellis personnage" -- commande args…
#   --ram     minimum de mémoire vive pour démarrer (K, M ou G) ; défaut : aucun, le calcul démarre dès que le verrou
#             est libre et reçoit tout ce qui est disponible
#   --carte   mémoire libre de la carte exigée, en Mio ; défaut : toute la carte moins sa garde ; 0 : pas de carte
#   --nom     étiquette du journal
#   --attente secondes d'attente maximales du verrou puis de la mémoire (défaut 21600 = 6 h)
# Environnement (pour les tests) : AURORA_VERROU_LOURD (fichier verrou), AURORA_VERROU_LOURD_JOURNAL (journal),
#   AURORA_VERROU_LOURD_MARGE_MO (garde de mémoire vive laissée au système, défaut 3072 Mio),
#   AURORA_VERROU_LOURD_GARDE_CARTE_MO (garde de la carte, défaut 1024 Mio),
#   AURORA_VERROU_LOURD_SANS_SCOPE=1 (lance sans systemd-run, quand le gestionnaire utilisateur manque),
#   AURORA_VERROU_LOURD_PAS_S (pas d'attente de la mémoire, défaut 30 s),
#   AURORA_VERROU_LOURD_FILE (file des tickets, défaut <verrou>.file),
#   AURORA_VERROU_LOURD_PAS_TOUR_S (pas d'attente de son tour, défaut 0,5 s).
# Codes : celui de la commande ; 3 besoin impossible ; 4 verrou ou mémoire non obtenus dans le délai ; 2 usage.
#
# Sûreté face aux modifications (06/12/2026) : bash lit un script AU FIL de son exécution. Le 05/12, la version à tickets
# a été écrite EN PLACE pendant que des demandes attendaient avec l'ancienne : elles ont relu le fichier modifié au
# milieu de leur boucle et tourné sur « FILE_ATT : variable sans liaison », en gardant le verrou ouvert sans ticket, ce
# qui bloquait toute la file (carte à 0 %). Tout le corps est donc dans la fonction `main`, que bash lit en entier avant
# de l'exécuter, et la dernière ligne est `main "$@"; exit $?`. Toute mise à jour passe par un fichier temporaire du
# même dossier puis `mv` (renommage atomique) : une demande en cours garde l'ancien fichier ouvert.

main() {
  set -u
  RACINE_SORTIES=/home/juan/AuroraIA/application/output/3d/juge
  VERROU=${AURORA_VERROU_LOURD:-$RACINE_SORTIES/vague_20261128/carte.verrou}
  JOURNAL=${AURORA_VERROU_LOURD_JOURNAL:-$RACINE_SORTIES/verrou_lourd/journal.log}
  # Marge : ce que le bureau, le navigateur et les sessions gardent en marche. Mesuré le 05/12/2026 à 21 h 47, poste
  # au repos après le redémarrage : 6,2 Gio utilisés sur 30,5 ; 3 Gio laissés en plus du besoin déclaré.
  MARGE_MO=${AURORA_VERROU_LOURD_MARGE_MO:-3072}
  # Garde de la carte : 745 Mio jamais libres au repos (nvidia-smi, 05/12/2026 21 h 50 : 16 303 Mio au total, 15 558
  # libres, dont 285 tenus par le bureau), arrondis à 1 Gio.
  GARDE_CARTE_MO=${AURORA_VERROU_LOURD_GARDE_CARTE_MO:-1024}
  PAS_S=${AURORA_VERROU_LOURD_PAS_S:-30}
  RAM=0 CARTE=tout NOM="" ATTENTE=21600
  while [ $# -gt 0 ]; do
    case "$1" in
      --ram) RAM=$2; shift 2 ;;
      --carte) CARTE=$2; shift 2 ;;
      --nom) NOM=$2; shift 2 ;;
      --attente) ATTENTE=$2; shift 2 ;;
      --) shift; break ;;
      *) echo "verrou_lourd: option inconnue $1" >&2; exit 2 ;;
    esac
  done
  [ $# -gt 0 ] || { echo "usage: verrou_lourd.sh [--ram minimum] [--carte Mio] [--nom x] -- commande" >&2; exit 2; }

  en_mo() {  # 10G -> 10240, 512M -> 512, 2048K -> 2
    local v=${1%[KkMmGg]} u=${1: -1}
    case "$u" in G|g) echo $((v * 1024)) ;; M|m) echo "$v" ;; K|k) echo $((v / 1024)) ;; *) echo $(( $1 / 1048576 )) ;; esac
  }
  BESOIN_MO=$(en_mo "$RAM")
  TOTAL_MO=$(( $(awk '/^MemTotal:/ {print $2}' /proc/meminfo) / 1024 ))
  dispo_mo() { echo $(( $(awk '/^MemAvailable:/ {print $2}' /proc/meminfo) / 1024 )); }
  carte_libre_mo() { nvidia-smi --query-gpu=memory.free --format=csv,noheader,nounits 2>/dev/null | head -1 | tr -d ' '; }
  carte_totale_mo() { nvidia-smi --query-gpu=memory.total --format=csv,noheader,nounits 2>/dev/null | head -1 | tr -d ' '; }
  mkdir -p "$(dirname "$JOURNAL")" "$(dirname "$VERROU")"
  noter() { echo "$(date '+%F %T') pid=$$ nom=\"$NOM\" $*" >> "$JOURNAL"; }

  if [ "$BESOIN_MO" -gt $((TOTAL_MO - MARGE_MO)) ]; then
    noter "REFUS besoin_ram=${BESOIN_MO}Mo > memoire_totale=${TOTAL_MO}Mo - garde=${MARGE_MO}Mo"
    echo "verrou_lourd: besoin de ${BESOIN_MO} Mo > mémoire totale ${TOTAL_MO} Mo moins la garde : impossible sur ce poste" >&2
    exit 3
  fi
  if [ "$CARTE" = tout ]; then
    TOT_C=$(carte_totale_mo)
    CARTE=$(( ${TOT_C:-0} > GARDE_CARTE_MO ? ${TOT_C:-0} - GARDE_CARTE_MO : 0 ))
  fi
  if [ "$CARTE" -gt 0 ]; then
    TOT_C=$(carte_totale_mo)
    if [ -z "$TOT_C" ] || [ "$CARTE" -gt "$TOT_C" ]; then
      noter "REFUS besoin_carte=${CARTE}Mio > carte=${TOT_C:-absente}"
      echo "verrou_lourd: besoin carte ${CARTE} Mio > carte ${TOT_C:-absente}" >&2
      exit 3
    fi
  fi

  # Ordre d'arrivée (05/12/2026) : flock seul ne sert pas les demandes dans l'ordre où elles arrivent ; un calcul en
  # attente depuis 22 h 32 voyait passer devant lui chaque nouvelle demande des autres fils. Chaque demande prend donc un
  # ticket dans une file (fichier « <verrou>.file », protégée par son propre flock court) et n'essaie le verrou que
  # lorsqu'elle est la première demande PRÊTE de la file. Un ticket dont le processus n'existe plus (même PID, même date
  # de démarrage) est sauté et retiré. Une demande qui attend de la mémoire passe « memoire » : elle garde sa place mais
  # laisse passer celles qui tiennent dans le reste, et redevient « prete » à chaque essai.
  # Compatibilité : un processus qui a le verrou ouvert sans ticket (ancienne version du script en attente, ou appel
  # historique `flock carte.verrou …`) passe avant toute demande à ticket.
  FILE_ATT=${AURORA_VERROU_LOURD_FILE:-$VERROU.file}
  PAS_TOUR=${AURORA_VERROU_LOURD_PAS_TOUR_S:-0.5}
  VR=$(realpath -m "$VERROU")
  champ_stat() { sed 's/^.*) //' "/proc/$1/stat" 2>/dev/null | awk -v n="$2" '{print $n}'; }   # n compté après « ) »
  DEMARRAGE=$(champ_stat $$ 20)
  sous_file() { ( flock -w 30 8 || exit 1; "$@" ) 8>>"$FILE_ATT.verrou"; }
  _prendre() { touch "$FILE_ATT"; _reprendre_ticket; }   # même chemin qu'une reprise : jamais un ticket en double
  _etat() { [ -f "$FILE_ATT" ] && sed -i "s/^$$ $DEMARRAGE .*/$$ $DEMARRAGE $1/" "$FILE_ATT"; }
  _retirer() { [ -f "$FILE_ATT" ] && sed -i "/^$$ $DEMARRAGE /d" "$FILE_ATT"; }
  # Disque plein (06/12/2026, 17 h 08) : `_nettoyer` réécrivait la file dans un fichier temporaire que le disque plein
  # laissait VIDE, puis le renommait : deux demandes vivantes ont perdu leur ticket, gardaient le verrou ouvert sans
  # ticket (donc « anciennes » pour les autres) et attendaient un tour qui ne venait plus : toute la file s'est figée.
  # D'où deux règles : une réécriture n'est installée que si elle contient exactement les tickets vivants comptés (sinon
  # l'ancien fichier reste), et une demande qui ne retrouve plus son ticket le reprend à sa place d'origine (ordre de
  # démarrage du processus, la même clé que le ticket).
  _ecrire_file() {   # _ecrire_file TMP ATTENDU : installe TMP s'il contient ATTENDU lignes, sinon garde l'ancien fichier
    local n
    n=$(grep -c . "$1" 2>/dev/null) || n=0
    if [ "$n" -eq "$2" ]; then mv -f "$1" "$FILE_ATT" && return 0; fi
    rm -f "$1"
    return 1
  }
  _nettoyer() {   # garde les tickets vivants, dans leur ordre
    [ -f "$FILE_ATT" ] || return 0
    local tmp="$FILE_ATT.tmp.$$" pid dem etat vivants=0
    { : > "$tmp"; } 2>/dev/null || { rm -f "$tmp" 2>/dev/null; return 1; }
    while read -r pid dem etat; do
      if [ -n "$pid" ] && [ "$(champ_stat "$pid" 20)" = "$dem" ]; then
        vivants=$((vivants + 1))
        echo "$pid $dem $etat" >> "$tmp" || { rm -f "$tmp"; return 1; }
      fi
    done < "$FILE_ATT"
    _ecrire_file "$tmp" "$vivants"
  }
  _reprendre_ticket() {   # remet le ticket perdu à sa place : avant le premier ticket démarré après ce processus
    grep -q "^$$ $DEMARRAGE " "$FILE_ATT" 2>/dev/null && return 0
    local tmp="$FILE_ATT.tmp.$$" n
    n=$(grep -c . "$FILE_ATT" 2>/dev/null) || n=0
    awk -v p="$$" -v d="$DEMARRAGE" 'BEGIN {fait = 0}
         NF && !fait && $2 + 0 > d + 0 {print p, d, "prete"; fait = 1}
         NF {print}
         END {if (!fait) print p, d, "prete"}' "$FILE_ATT" 2>/dev/null > "$tmp" 2>/dev/null || rm -f "$tmp" 2>/dev/null
    if [ -f "$tmp" ] && _ecrire_file "$tmp" $((n + 1)); then noter "TICKET_PRIS place d'origine (démarrage $DEMARRAGE)"; return 0; fi
    # Réécriture impossible (dossier ou disque plein) : un ajout en fin de fichier n'a pas besoin d'un nouveau fichier.
    echo "$$ $DEMARRAGE prete" >> "$FILE_ATT" && noter "TICKET_PRIS en fin de file (réécriture impossible)"
  }
  _mon_tour() {
    _nettoyer
    _reprendre_ticket
    [ "$(awk '$3 == "prete" {print $1; exit}' "$FILE_ATT")" = "$$" ]
  }
  est_de_la_file() {   # le processus ou l'un de ses ancêtres a un ticket (un calcul lancé, une sous-commande du script)
    local p=$1 i=0
    while [ "${p:-0}" -gt 1 ] && [ $i -lt 64 ]; do
      awk -v p="$p" '$1 == p {t=1} END {exit !t}' "$FILE_ATT" 2>/dev/null && return 0
      p=$(champ_stat "$p" 2); i=$((i + 1))
      [ -n "$p" ] || return 0      # processus disparu entre-temps (une sous-commande éphémère) : il n'attend rien
    done
    return 1
  }
  anciens_en_attente() {   # processus qui ont le verrou ouvert sans ticket
    local fd pid
    for fd in $(find /proc/[0-9]*/fd -maxdepth 1 -lname "$VR" 2>/dev/null); do
      pid=${fd#/proc/}; pid=${pid%%/*}
      est_de_la_file "$pid" || return 0
    done
    return 1
  }
  trap 'sous_file _retirer' EXIT
  sous_file _prendre
  exec 9>>"$VERROU"
  debut=$(date +%s)
  noter "ATTENTE verrou=$VERROU besoin_ram=${BESOIN_MO}Mo besoin_carte=${CARTE}Mio ticket=$(grep -c . "$FILE_ATT")"
  # Le verrou n'est gardé que si la mémoire suffit : un calcul qui attend de la mémoire le RELÂCHE pendant son attente,
  # sinon un besoin que le poste ne couvre pas encore (24 Gio déclarés, 23 Gio disponibles au repos, 05/12 21 h 50)
  # bloque toute la file jusqu'à son délai.
  MOTIF_ATTENTE=verrou
  while :; do
    if [ $(( $(date +%s) - debut )) -ge "$ATTENTE" ]; then
      if [ "$MOTIF_ATTENTE" = memoire ]; then
        noter "ABANDON memoire insuffisante dispo=${D}Mo carte_libre=${C}Mio"
        echo "verrou_lourd: mémoire insuffisante après ${ATTENTE} s (dispo ${D} Mo, carte ${C} Mio)" >&2
      else
        noter "ABANDON verrou non obtenu en ${ATTENTE}s"
        echo "verrou_lourd: verrou non obtenu en ${ATTENTE} s" >&2
      fi
      exit 4
    fi
    if sous_file _mon_tour && ! anciens_en_attente && flock -n 9; then
      D=$(dispo_mo); C=$(carte_libre_mo); C=${C:-0}
      if [ "$D" -gt $((BESOIN_MO + MARGE_MO)) ] && { [ "$CARTE" -eq 0 ] || [ "$C" -ge "$CARTE" ]; }; then break; fi
      flock -u 9
      MOTIF_ATTENTE=memoire
      sous_file _etat memoire
      noter "ATTENTE_MEMOIRE dispo=${D}Mo carte_libre=${C}Mio (verrou relâché)"
      sleep "$PAS_S"
      sous_file _etat prete
    else
      LC_ALL=C sleep "$PAS_TOUR"
    fi
  done
  PLAFOND_MO=$(( D - MARGE_MO ))
  noter "DEBUT dispo=${D}Mo plafond=${PLAFOND_MO}Mo carte_libre=${C}Mio attendu=$(( $(date +%s) - debut ))s commande=\"$*\""
  t0=$(date +%s)
  if [ "${AURORA_VERROU_LOURD_SANS_SCOPE:-0}" = 1 ]; then
    "$@" 9>&-
  else
    systemd-run --user --scope -q -p MemoryMax="${PLAFOND_MO}M" -p MemorySwapMax=0 "$@" 9>&-
  fi
  code=$?
  flock -u 9
  noter "FIN code=$code duree=$(( $(date +%s) - t0 ))s"
  exit $code
}

main "$@"; exit $?
