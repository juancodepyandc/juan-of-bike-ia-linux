"""Faire de la place sur la carte graphique avant de charger un modèle : un seul endroit, pour toute la génération.

Plusieurs programmes se partagent la même carte sans se connaître : ComfyUI garde ses modèles d'image en mémoire
après une référence, Ollama garde « chaud » le dernier modèle de langage ou de vision, et chaque étape lourde du
pipeline tourne dans son propre processus. Mesuré sur le banc du 21/11/2026 : deux demandes d'objets à concevoir
ont échoué en trois minutes sur « CUDA error: out of memory », parce que la carte était encore pleine des modèles
de la demande précédente au moment où le modèle de conception s'est chargé.

Ce module ne connaît ni sujet ni modèle. Il mesure la mémoire libre, demande aux autres programmes de rendre la
leur, attend que ce soit RÉELLEMENT fait (une décharge n'est pas instantanée), et dit ce qu'il a obtenu. Il ne
décide pas à la place de l'appelant : si la place manque encore, il le dit, chiffres à l'appui.

Toutes les entrées-sorties passent par `Sondes`, pour que la logique se prouve sans carte graphique.
"""
from __future__ import annotations

import json
import os
import subprocess
import time
import urllib.request
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable

SCHEMA = "aurora.memoire-gpu.v1"

ATTENTE_MAX_S = 90.0        # mesuré : la décharge d'un modèle de 13 Go par Ollama prend plusieurs dizaines de secondes
PAS_S = 1.0                 # intervalle entre deux lectures de la mémoire
STABLE_S = 4.0              # la mémoire libre ne bouge plus depuis ce temps : la décharge est finie
STABLE_MO = 64.0            # variation en dessous de laquelle deux lectures sont tenues pour égales
MARGE_MO = 512.0            # un modèle demande un peu plus que sa taille (contexte, tampons de calcul)

# Ce que disent les pilotes et les serveurs quand la mémoire manque. Reconnaître la panne permet de la traiter
# (faire de la place, recommencer) au lieu de la rapporter comme une erreur du modèle.
_MOTS_DU_MANQUE = ("out of memory", "outofmemory", "cuda error: out of memory", "insufficient memory",
                   "not enough memory", "failed to allocate", "unable to allocate", "mémoire insuffisante")


def est_un_manque_de_memoire(texte: Any) -> bool:
    """Vrai si un message d'erreur dit que la mémoire (graphique ou vive) a manqué."""
    bas = str(texte or "").lower()
    return any(mot in bas for mot in _MOTS_DU_MANQUE)


def _url_ollama() -> str:
    return os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/")


def _url_comfyui() -> str:
    return os.environ.get("COMFYUI_URL", "http://127.0.0.1:8188").rstrip("/")


def _lire_vram() -> dict[str, float] | None:
    try:
        sortie = subprocess.run(["nvidia-smi", "--query-gpu=memory.free,memory.total", "--format=csv,noheader,nounits"],
                                capture_output=True, text=True, timeout=10)
        libre = total = 0.0
        for ligne in sortie.stdout.strip().splitlines():
            a, b = (float(x) for x in ligne.split(","))
            libre, total = libre + a, total + b
        return {"libre_mo": libre, "total_mo": total} if total > 0 else None
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def _occupants() -> list[dict[str, Any]]:
    """Programmes qui tiennent de la mémoire graphique, du plus gros au plus petit (nvidia-smi). Sert à dire QUI
    occupe la carte quand la place manque ; une sonde en panne rend une liste vide."""
    try:
        sortie = subprocess.run(["nvidia-smi", "--query-compute-apps=pid,used_memory,process_name",
                                 "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=10)
        lignes = []
        for ligne in sortie.stdout.strip().splitlines():
            pid, memoire, nom = (x.strip() for x in ligne.split(",", 2))
            lignes.append({"pid": int(pid), "mo": float(memoire), "programme": nom.rsplit("/", 1)[-1]})
        return sorted(lignes, key=lambda o: -o["mo"])
    except (OSError, ValueError, subprocess.SubprocessError):
        return []


def _ollama_charges() -> list[str]:
    with urllib.request.urlopen(_url_ollama() + "/api/ps", timeout=8) as reponse:
        return [str(m.get("name")) for m in json.loads(reponse.read().decode("utf-8")).get("models", []) if m.get("name")]


def _ollama_decharger(nom: str) -> None:
    requete = urllib.request.Request(_url_ollama() + "/api/generate",
                                     data=json.dumps({"model": nom, "keep_alive": 0, "stream": False}).encode("utf-8"),
                                     headers={"Content-Type": "application/json"})
    urllib.request.urlopen(requete, timeout=30).read()


def _comfyui_liberer() -> None:
    requete = urllib.request.Request(_url_comfyui() + "/free",
                                     data=json.dumps({"unload_models": True, "free_memory": True}).encode("utf-8"),
                                     headers={"Content-Type": "application/json"})
    urllib.request.urlopen(requete, timeout=10).read()


@dataclass
class Sondes:
    """Les accès au monde réel. Un test les remplace ; la production garde les valeurs par défaut."""
    vram: Callable[[], dict[str, float] | None] = _lire_vram
    ollama_charges: Callable[[], list[str]] = _ollama_charges
    ollama_decharger: Callable[[str], None] = _ollama_decharger
    comfyui_liberer: Callable[[], None] = _comfyui_liberer
    occupants: Callable[[], list[dict[str, Any]]] = _occupants
    horloge: Callable[[], float] = time.monotonic
    dormir: Callable[[float], None] = time.sleep


@dataclass
class Bilan:
    """Ce qui a été fait et ce qui a été obtenu, chiffré."""
    besoin_mo: float | None
    avant_mo: float | None = None
    apres_mo: float | None = None
    total_mo: float | None = None
    liberes: list[str] = field(default_factory=list)
    pannes: list[str] = field(default_factory=list)
    attente_s: float = 0.0
    suffisant: bool | None = None
    action: str = "aucune"
    # Qui tient la carte quand la place manque encore après libération (programme, Mo) : sans cela une panne de
    # mémoire ne dit pas à cause de qui.
    occupants: list[dict[str, Any]] = field(default_factory=list)

    def dict(self) -> dict[str, Any]:
        return {"schema": SCHEMA, **self.__dict__}


def _attendre(sondes: Sondes, besoin_mo: float | None, attente_max_s: float) -> tuple[float | None, float]:
    """Attend que la mémoire soit rendue : le besoin est couvert, ou la mémoire libre ne bouge plus."""
    debut = sondes.horloge()
    precedent = None
    stable_depuis = debut
    libre = None
    while True:
        etat = sondes.vram()
        if etat is None:
            return None, sondes.horloge() - debut
        libre = etat["libre_mo"]
        maintenant = sondes.horloge()
        if besoin_mo is not None and libre >= besoin_mo:
            break
        if precedent is None or abs(libre - precedent) > STABLE_MO:
            stable_depuis = maintenant
        elif maintenant - stable_depuis >= STABLE_S:
            break
        if maintenant - debut >= attente_max_s:
            break
        precedent = libre
        sondes.dormir(PAS_S)
    return libre, sondes.horloge() - debut


def faire_place(besoin_mo: float | None = None, *, garder: Iterable[str] = (), attente_max_s: float = ATTENTE_MAX_S,
                dire: Callable[[str], None] | None = None, sondes: Sondes | None = None) -> dict[str, Any]:
    """Rend la mémoire graphique tenue par les AUTRES programmes, puis attend qu'elle soit réellement libre.

    `besoin_mo` : mémoire que l'appelant veut charger ; s'il est donné et déjà disponible (marge comprise), rien
    n'est déchargé — vider le cache d'un autre programme a un coût, son rechargement. Sans besoin, tout est rendu.
    `garder` : modèles Ollama à ne pas décharger (celui que l'appelant va justement utiliser).
    Le bilan dit ce qui a été libéré, la mémoire avant et après, et si le besoin est couvert. Une sonde en panne
    est notée dans `pannes` : elle n'arrête pas les autres libérations et n'est jamais prise pour un succès.
    """
    sondes = sondes or Sondes()
    bilan = Bilan(besoin_mo=None if besoin_mo is None else float(besoin_mo))
    cible = None if besoin_mo is None else float(besoin_mo) + MARGE_MO
    etat = sondes.vram()
    if etat is None:
        bilan.pannes.append("mémoire graphique illisible (nvidia-smi)")
    else:
        bilan.avant_mo, bilan.total_mo = etat["libre_mo"], etat["total_mo"]
        # Un besoin plus grand que la carte ne sera jamais couvert par la carte seule : le serveur de modèles
        # répartit alors entre carte et mémoire vive. On vise donc au plus toute la carte.
        if cible is not None:
            cible = min(cible, etat["total_mo"])
        if cible is not None and etat["libre_mo"] >= cible:
            bilan.apres_mo, bilan.suffisant = etat["libre_mo"], True
            return bilan.dict()
    a_garder = {str(n) for n in garder}
    try:
        for nom in sondes.ollama_charges():
            if nom in a_garder:
                continue
            try:
                sondes.ollama_decharger(nom)
                bilan.liberes.append("ollama:" + nom)
            except Exception as erreur:  # noqa: BLE001 - une décharge refusée est dite, les autres continuent
                bilan.pannes.append("décharge de %s : %s" % (nom, erreur))
    except Exception as erreur:  # noqa: BLE001 - Ollama arrêté ne tient pas de mémoire : dit, pas bloquant
        bilan.pannes.append("liste des modèles Ollama : %s" % erreur)
    try:
        sondes.comfyui_liberer()
        bilan.liberes.append("comfyui")
    except Exception as erreur:  # noqa: BLE001 - ComfyUI arrêté ne tient pas de mémoire : dit, pas bloquant
        bilan.pannes.append("libération de ComfyUI : %s" % erreur)
    bilan.action = "liberation"
    # Une décharge demandée n'est pas une décharge faite : le serveur de modèles la fait après avoir répondu.
    # Mesuré le 21/11/2026 : un modèle rappelé trois secondes après sa propre décharge tombe en panne de mémoire,
    # et « la mémoire libre ne bouge plus » se lit aussi quand la décharge n'a pas commencé. On attend donc
    # d'abord que le serveur ne liste plus les modèles qu'on lui a fait décharger.
    demandes = {l.partition(":")[2] for l in bilan.liberes if l.startswith("ollama:")}
    debut_decharge = sondes.horloge()
    while demandes and sondes.horloge() - debut_decharge < attente_max_s:
        try:
            encore = demandes & set(sondes.ollama_charges())
        except Exception:  # noqa: BLE001 - serveur injoignable : il ne tient plus rien à attendre
            break
        if not encore:
            break
        sondes.dormir(PAS_S)
    if etat is not None:
        bilan.apres_mo, bilan.attente_s = _attendre(sondes, cible, attente_max_s)
        bilan.attente_s = round(sondes.horloge() - debut_decharge, 1)     # décharge du serveur comprise
        if bilan.apres_mo is not None:
            bilan.suffisant = True if cible is None else bilan.apres_mo >= cible
    if bilan.suffisant is not True:
        try:
            bilan.occupants = list(sondes.occupants())[:6]
        except Exception:  # noqa: BLE001 - le diagnostic ne bloque jamais la libération
            bilan.occupants = []
    if dire:
        dire("mémoire graphique : %s Mo libres avant, %s après (%s)%s" % (
            "?" if bilan.avant_mo is None else round(bilan.avant_mo),
            "?" if bilan.apres_mo is None else round(bilan.apres_mo),
            ", ".join(bilan.liberes) or "rien à libérer",
            "" if not bilan.occupants else " ; la carte est encore tenue par " + ", ".join(
                "%s (%d Mo)" % (o.get("programme"), o.get("mo") or 0) for o in bilan.occupants)))
    return bilan.dict()


def texte_d_une_erreur(erreur: BaseException) -> str:
    """Tout ce qu'une erreur dit, corps de la réponse HTTP compris.

    Le message d'une erreur HTTP ne porte que son code (« HTTP Error 500 ») ; la cause (« CUDA error: out of
    memory ») est dans le corps. Le corps ne se lit qu'une fois : il est gardé sur l'erreur pour qui la relira.
    """
    texte = "%s: %s" % (type(erreur).__name__, erreur)
    corps = getattr(erreur, "_aurora_corps", None)
    if corps is None:
        lire = getattr(erreur, "read", None)
        if callable(lire):
            try:
                corps = lire().decode("utf-8", "replace")
            except Exception:  # noqa: BLE001 - corps déjà lu ou connexion fermée : il reste le message
                corps = ""
            try:
                erreur._aurora_corps = corps
            except Exception:  # noqa: BLE001
                pass
    return texte + (" | " + corps[:600] if corps else "")


def est_une_panne_de_serveur(erreur: BaseException) -> bool:
    """Erreur 5xx d'un serveur de modèles : le serveur a échoué en cours de travail (le plus souvent faute de
    mémoire), la demande elle-même n'est pas en cause."""
    code = getattr(erreur, "code", None)
    return isinstance(code, int) and 500 <= code < 600


def avec_reprise(appel: Callable[[], Any], *, dire: Callable[[str], None] | None = None,
                 sondes: Sondes | None = None) -> Any:
    """Lance `appel` ; s'il échoue faute de mémoire, rend la mémoire des autres programmes et recommence UNE fois.

    Un modèle chargé pendant qu'un autre programme tient la carte se répartit mal et tombe en cours de réponse.
    Le remède n'est pas un modèle plus petit (la qualité de la lecture en dépend) : c'est de faire de la place
    et de recharger le même. Une seconde panne est rendue telle quelle, avec le corps de l'erreur.
    """
    try:
        return appel()
    except Exception as erreur:  # noqa: BLE001 - seules les pannes de mémoire sont reprises, le reste remonte
        texte = texte_d_une_erreur(erreur)
        if not (est_un_manque_de_memoire(texte) or est_une_panne_de_serveur(erreur)):
            raise
        bilan = faire_place(dire=dire, sondes=sondes)
        if dire:
            dire("manque de mémoire graphique (%s) — %s Mo libres après libération, nouvel essai" % (
                texte[:120], "?" if bilan.get("apres_mo") is None else round(bilan["apres_mo"])))
        return appel()


def main() -> int:
    import argparse
    a = argparse.ArgumentParser(description="Rendre la mémoire graphique tenue par ComfyUI et Ollama")
    a.add_argument("--besoin-mo", type=float, help="mémoire à obtenir ; rien n'est déchargé si elle est déjà libre")
    a.add_argument("--garder", action="append", default=[], help="modèle Ollama à ne pas décharger")
    args = a.parse_args()
    bilan = faire_place(args.besoin_mo, garder=args.garder, dire=print)
    print(json.dumps(bilan, ensure_ascii=False, indent=1))
    return 0 if bilan["suffisant"] is not False else 2


if __name__ == "__main__":
    raise SystemExit(main())
