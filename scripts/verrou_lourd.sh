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
#   4. écrit dans le journal qui tient le verrou, depuis quand, avec quel minimum, quel plafond, et la fin.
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
#   AURORA_VERROU_LOURD_PAS_S (pas d'attente de la mémoire, défaut 30 s).
# Codes : celui de la commande ; 3 besoin impossible ; 4 verrou ou mémoire non obtenus dans le délai ; 2 usage.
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

exec 9>>"$VERROU"
debut=$(date +%s)
noter "ATTENTE verrou=$VERROU besoin_ram=${BESOIN_MO}Mo besoin_carte=${CARTE}Mio"
# Le verrou n'est gardé que si la mémoire suffit : un calcul qui attend de la mémoire le RELÂCHE pendant son attente,
# sinon un besoin que le poste ne couvre pas encore (24 Gio déclarés, 23 Gio disponibles au repos, 05/12 21 h 50)
# bloque toute la file jusqu'à son délai.
while :; do
  reste=$(( ATTENTE - ($(date +%s) - debut) )); [ "$reste" -lt 0 ] && reste=0
  if ! flock -w "$reste" 9; then
    noter "ABANDON verrou non obtenu en ${ATTENTE}s"
    echo "verrou_lourd: verrou non obtenu en ${ATTENTE} s" >&2
    exit 4
  fi
  D=$(dispo_mo); C=$(carte_libre_mo); C=${C:-0}
  if [ "$D" -gt $((BESOIN_MO + MARGE_MO)) ] && { [ "$CARTE" -eq 0 ] || [ "$C" -ge "$CARTE" ]; }; then break; fi
  flock -u 9
  if [ $(( $(date +%s) - debut )) -ge "$ATTENTE" ]; then
    noter "ABANDON memoire insuffisante dispo=${D}Mo carte_libre=${C}Mio"
    echo "verrou_lourd: mémoire insuffisante après ${ATTENTE} s (dispo ${D} Mo, carte ${C} Mio)" >&2
    exit 4
  fi
  noter "ATTENTE_MEMOIRE dispo=${D}Mo carte_libre=${C}Mio (verrou relâché)"
  sleep "$PAS_S"
done
PLAFOND_MO=$(( D - MARGE_MO ))
noter "DEBUT dispo=${D}Mo plafond=${PLAFOND_MO}Mo carte_libre=${C}Mio attendu=$(( $(date +%s) - debut ))s commande=\"$*\""
t0=$(date +%s)
if [ "${AURORA_VERROU_LOURD_SANS_SCOPE:-0}" = 1 ]; then
  "$@"
else
  systemd-run --user --scope -q -p MemoryMax="${PLAFOND_MO}M" -p MemorySwapMax=0 "$@"
fi
code=$?
noter "FIN code=$code duree=$(( $(date +%s) - t0 ))s"
exit $code
