#!/usr/bin/env bash
# Verrou des calculs lourds du poste (mémoire vive ET carte graphique), partagé par tous les fils.
#
# Pourquoi (05/12/2026) : le PC de Juan (30,5 Go de mémoire vive, carte de 16 Go) a gelé quand plusieurs fils
# lourds tournaient en même temps (HY-Motion sur le processeur, Ollama déchargé sur le processeur, rejeux de la loi
# de visibilité). Règle : UN SEUL calcul lourd à la fois, sur la carte comme en mémoire vive.
#
# Ce que fait ce script, dans l'ordre :
#   1. prend le verrou commun (flock, le fichier historique de la carte, pour que les anciens appels
#      `flock .../carte.verrou` restent exclusifs avec celui-ci) ; attend sinon, jusqu'à --attente secondes ;
#   2. vérifie, verrou tenu, que la mémoire vive disponible (MemAvailable) couvre le besoin déclaré plus la marge,
#      et que la carte a assez de mémoire libre (nvidia-smi) ; attend sinon (même limite) ;
#   3. lance la commande sous `systemd-run --user --scope -p MemoryMax=<besoin> -p MemorySwapMax=0` : le noyau la
#      tue au dépassement au lieu de faire geler le poste ;
#   4. écrit dans le journal qui tient le verrou, depuis quand, avec quel besoin, ce qu'il restait, et la fin.
#
# Un besoin plus grand que la mémoire totale du poste (ou que la carte) est refusé tout de suite (code 3) : attendre
# ne le rendrait jamais possible.
#
# Usage :
#   scripts/verrou_lourd.sh --ram 10G [--carte 15000] [--nom "porte personnage"] [--attente 21600] -- commande args…
#   --ram     besoin en mémoire vive (K, M ou G ; plafond MemoryMax de la commande) — obligatoire
#   --carte   mémoire libre de la carte exigée, en Mio (0 par défaut : la commande ne prend pas la carte)
#   --nom     étiquette du journal
#   --attente secondes d'attente maximales du verrou puis de la mémoire (défaut 21600 = 6 h)
# Environnement (pour les tests) : AURORA_VERROU_LOURD (fichier verrou), AURORA_VERROU_LOURD_JOURNAL (journal),
#   AURORA_VERROU_LOURD_MARGE_MO (marge de mémoire vive laissée au système, défaut 3072 Mio),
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
PAS_S=${AURORA_VERROU_LOURD_PAS_S:-30}
RAM="" CARTE=0 NOM="" ATTENTE=21600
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
[ -n "$RAM" ] && [ $# -gt 0 ] || { echo "usage: verrou_lourd.sh --ram 10G [--carte Mio] [--nom x] -- commande" >&2; exit 2; }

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

if [ "$BESOIN_MO" -gt "$TOTAL_MO" ]; then
  noter "REFUS besoin_ram=${BESOIN_MO}Mo > memoire_totale=${TOTAL_MO}Mo"
  echo "verrou_lourd: besoin de ${BESOIN_MO} Mo > mémoire totale ${TOTAL_MO} Mo : impossible sur ce poste" >&2
  exit 3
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
if ! flock -w "$ATTENTE" 9; then
  noter "ABANDON verrou non obtenu en ${ATTENTE}s"
  echo "verrou_lourd: verrou non obtenu en ${ATTENTE} s" >&2
  exit 4
fi
while :; do
  D=$(dispo_mo); C=$(carte_libre_mo); C=${C:-0}
  if [ "$D" -ge $((BESOIN_MO + MARGE_MO)) ] && { [ "$CARTE" -eq 0 ] || [ "$C" -ge "$CARTE" ]; }; then break; fi
  if [ $(( $(date +%s) - debut )) -ge "$ATTENTE" ]; then
    noter "ABANDON memoire insuffisante dispo=${D}Mo carte_libre=${C}Mio"
    echo "verrou_lourd: mémoire insuffisante après ${ATTENTE} s (dispo ${D} Mo, carte ${C} Mio)" >&2
    exit 4
  fi
  noter "ATTENTE_MEMOIRE dispo=${D}Mo carte_libre=${C}Mio"
  sleep "$PAS_S"
done
noter "DEBUT dispo=${D}Mo carte_libre=${C}Mio attendu=$(( $(date +%s) - debut ))s commande=\"$*\""
t0=$(date +%s)
if [ "${AURORA_VERROU_LOURD_SANS_SCOPE:-0}" = 1 ]; then
  "$@"
else
  systemd-run --user --scope -q -p MemoryMax="${BESOIN_MO}M" -p MemorySwapMax=0 "$@"
fi
code=$?
noter "FIN code=$code duree=$(( $(date +%s) - t0 ))s"
exit $code
