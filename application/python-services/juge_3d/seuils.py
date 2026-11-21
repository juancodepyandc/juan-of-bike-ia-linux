"""Seuils du juge général et leur cliquet : un seuil ne se resserre que sur une mesure prouvée, et ne se relâche jamais.

L'ancien cliquet était un compteur : il montait d'un cran à chaque tour, ses seuils suivaient une droite jusqu'à
un plafond, et une fois ce plafond atteint (niveau 310, pour un état arrivé à 884) plus rien ne bougeait. Monter
le niveau ne prouvait rien et ne changeait rien.

Ici un seuil a une valeur de BASE, écrite avec son origine (une définition géométrique, ou une mesure datée sur
des fichiers réels). Chaque livraison ACCEPTÉE consigne ce qu'elle a réellement mesuré. Quand assez de
livraisons acceptées montrent que le système fait durablement mieux que le seuil, celui-ci se rapproche du
niveau prouvé — jamais au-delà de ce qui a été mesuré, jamais en arrière. Le niveau du cliquet compte les
resserrements réels : il ne monte que si un seuil a effectivement bougé, et chaque mouvement garde sa preuve.

La valeur effective d'un seuil est toujours la plus stricte entre sa base et son état : effacer le fichier d'état
ne relâche rien en dessous de la base, et un état corrompu ne peut pas assouplir le juge.
"""
from __future__ import annotations

import json
import os
import tempfile
import time
from pathlib import Path
from typing import Any

SCHEMA = "aurora.juge-3d.seuils.v1"
RACINE = Path(__file__).resolve().parents[3]
ETAT = RACINE / "modele" / "renforce" / "juge_3d_cliquet.json"

LIVRAISONS_MINIMALES = 8      # livraisons acceptées avant qu'un seuil puisse bouger
QUANTILE_PROUVE = 0.9         # niveau tenu par neuf livraisons acceptées sur dix
PART_DU_CHEMIN = 0.5          # un resserrement parcourt la moitié de l'écart entre le seuil et le niveau prouvé
ECHANTILLONS_GARDES = 200     # mémoire glissante par seuil

# cle -> (sens, valeur de base, origine). « max » : la mesure doit rester sous le seuil ; « min » : au-dessus.
BASE: dict[str, tuple[str, float, str]] = {}
# Seuils posés par une DÉFINITION (« aucun fragment », « tous les sommets pondérés ») ou qui dépendent du contenu
# du sujet (un dos uni est légitimement moins détaillé qu'une face ouvragée) : les livraisons passées ne
# prouvent rien sur la suivante, le cliquet ne les touche pas.
FIXES: set[str] = set()


def declarer(cle: str, sens: str, valeur: float, origine: str, resserrable: bool = True) -> None:
    """Inscrit un seuil de base. Chaque instrument déclare les siens à côté des contrôles qui les emploient."""
    if sens not in ("max", "min"):
        raise ValueError("sens inconnu pour %s : %s" % (cle, sens))
    if cle in BASE and BASE[cle][:2] != (sens, float(valeur)):
        raise ValueError("le seuil %s est déjà déclaré avec une autre valeur" % cle)
    BASE[cle] = (sens, float(valeur), origine)
    if resserrable:
        FIXES.discard(cle)
    else:
        FIXES.add(cle)


def _plus_strict(sens: str, a: float, b: float) -> float:
    return min(a, b) if sens == "max" else max(a, b)


def lire(chemin: Path | None = None) -> dict[str, Any]:
    """État du cliquet. Un fichier absent ou illisible vaut un état vide : la base seule s'applique."""
    chemin = ETAT if chemin is None else Path(chemin)
    vide = {"schema": SCHEMA, "ratchet_level": 0, "seuils": {}, "echantillons": {}, "historique": []}
    try:
        etat = json.loads(chemin.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return vide
    if not isinstance(etat, dict):
        return vide
    for cle, defaut in vide.items():
        etat.setdefault(cle, defaut)
    return etat


def _ecrire(etat: dict[str, Any], chemin: Path) -> None:
    chemin.parent.mkdir(parents=True, exist_ok=True)
    descripteur, provisoire = tempfile.mkstemp(dir=str(chemin.parent), prefix=chemin.name, suffix=".tmp")
    try:
        with os.fdopen(descripteur, "w", encoding="utf-8") as flux:
            json.dump(etat, flux, ensure_ascii=False, indent=1)
        os.replace(provisoire, chemin)
    finally:
        if os.path.exists(provisoire):
            os.unlink(provisoire)


def valeur(cle: str, etat: dict[str, Any] | None = None) -> float:
    """Valeur effective : la plus stricte entre la base et l'état. Une clé non déclarée est une erreur."""
    sens, base, _ = BASE[cle]
    resserre = (etat if etat is not None else lire())["seuils"].get(cle)
    if not isinstance(resserre, (int, float)):
        return base
    return _plus_strict(sens, base, float(resserre))


def respecte(cle: str, mesure: float, etat: dict[str, Any] | None = None) -> bool:
    seuil = valeur(cle, etat)
    return mesure <= seuil if BASE[cle][0] == "max" else mesure >= seuil


def consigner(mesures: dict[str, float], chemin: Path | None = None) -> dict[str, Any]:
    """Consigne les mesures d'UNE livraison acceptée. Seules les clés déclarées et respectées sont gardées."""
    chemin = ETAT if chemin is None else Path(chemin)
    etat = lire(chemin)
    for cle, mesure in mesures.items():
        if cle not in BASE or not isinstance(mesure, (int, float)) or mesure != mesure:
            continue
        if not respecte(cle, float(mesure), etat):
            continue          # une mesure hors seuil ne vient pas d'une livraison acceptée : elle ne prouve rien
        serie = etat["echantillons"].setdefault(cle, [])
        serie.append(float(mesure))
        del serie[:-ECHANTILLONS_GARDES]
    _ecrire(etat, chemin)
    return etat


def _quantile(valeurs: list[float], q: float) -> float:
    tri = sorted(valeurs)
    position = q * (len(tri) - 1)
    bas = int(position)
    haut = min(bas + 1, len(tri) - 1)
    return tri[bas] + (tri[haut] - tri[bas]) * (position - bas)


def resserrer(chemin: Path | None = None, maintenant: float | None = None) -> list[dict[str, Any]]:
    """Rapproche chaque seuil du niveau que les livraisons acceptées ont prouvé. Rend les mouvements réels."""
    chemin = ETAT if chemin is None else Path(chemin)
    etat = lire(chemin)
    mouvements = []
    for cle, (sens, _, _) in BASE.items():
        serie = etat["echantillons"].get(cle) or []
        if cle in FIXES or len(serie) < LIVRAISONS_MINIMALES:
            continue
        actuel = valeur(cle, etat)
        # Niveau tenu par neuf livraisons sur dix : le 90e centile pour un plafond, le 10e pour un plancher.
        prouve = _quantile(serie, QUANTILE_PROUVE if sens == "max" else 1.0 - QUANTILE_PROUVE)
        candidat = actuel + PART_DU_CHEMIN * (prouve - actuel)
        if _plus_strict(sens, actuel, candidat) == actuel:
            continue          # le niveau prouvé n'est pas plus strict que le seuil : rien à resserrer
        etat["seuils"][cle] = candidat
        mouvement = {"cle": cle, "sens": sens, "avant": actuel, "apres": candidat, "niveau_prouve": prouve,
                     "livraisons": len(serie),
                     "date": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(maintenant))}
        mouvements.append(mouvement)
        etat["historique"].append(mouvement)
    if mouvements:
        etat["ratchet_level"] = int(etat.get("ratchet_level", 0)) + len(mouvements)
        _ecrire(etat, chemin)
    return mouvements


def tableau(etat: dict[str, Any] | None = None) -> dict[str, Any]:
    """Tous les seuils avec leur valeur effective et leur origine, pour le rapport d'un verdict."""
    etat = etat if etat is not None else lire()
    return {"ratchet_level": int(etat.get("ratchet_level", 0)),
            "seuils": {cle: {"sens": sens, "base": base, "valeur": valeur(cle, etat), "origine": origine,
                             "resserrable": cle not in FIXES,
                             "livraisons": len(etat["echantillons"].get(cle) or [])}
                       for cle, (sens, base, origine) in sorted(BASE.items())}}
