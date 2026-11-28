"""Seuils du juge général et leur cliquet : un seuil ne se resserre que sur une mesure prouvée, et ne se relâche jamais.

L'ancien cliquet était un compteur : il montait d'un cran à chaque tour, ses seuils suivaient une droite jusqu'à
un plafond, et une fois ce plafond atteint (niveau 310, pour un état arrivé à 884) plus rien ne bougeait. Monter
le niveau ne prouvait rien et ne changeait rien.

Ici un seuil a une valeur de BASE, écrite avec son origine (une définition géométrique, ou une mesure datée sur
des fichiers réels). Chaque livraison ACCEPTÉE consigne ce qu'elle a réellement mesuré. Quand assez de
livraisons acceptées montrent que le système fait durablement mieux que le seuil, celui-ci se rapproche du
niveau prouvé — jamais au-delà de ce qui a été mesuré, jamais en arrière. Le niveau du cliquet compte les
resserrements réels : il ne monte que si un seuil a effectivement bougé, et chaque mouvement garde sa preuve.

La valeur effective d'un seuil est toujours la plus stricte entre sa base et son état. Une copie de reprise
conserve le dernier état publié en cas d'interruption ou de corruption d'une des deux copies.
"""
from __future__ import annotations

from contextlib import contextmanager
import hashlib
import json
import math
import os
import tempfile
import time
from pathlib import Path
from typing import Any

SCHEMA = "aurora.juge-3d.seuils.v1"
RACINE = Path(__file__).resolve().parents[3]
ETAT = RACINE / "modele" / "renforce" / "juge_3d_cliquet.json"

LIVRAISONS_MINIMALES = 8      # livraisons acceptées avant qu'un seuil puisse bouger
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


def _copie(chemin: Path) -> Path:
    return chemin.with_suffix(chemin.suffix + ".reprise")


def _nombre(valeur: Any) -> bool:
    try:
        return type(valeur) in (int, float) and math.isfinite(valeur)
    except OverflowError:
        return False


def _empreinte(etat: dict[str, Any]) -> str:
    contenu = {cle: valeur for cle, valeur in etat.items() if cle != "sha256"}
    serialise = json.dumps(contenu, sort_keys=True, ensure_ascii=False, allow_nan=False)
    return hashlib.sha256(serialise.encode("utf-8")).hexdigest()


def _lire_etat(chemin: Path) -> dict[str, Any]:
    etat = json.loads(chemin.read_text(encoding="utf-8"))
    if not isinstance(etat, dict) or etat.get("schema") != SCHEMA:
        raise ValueError("Format d'état du cliquet inconnu")
    if any(type(etat.get(cle)) is not type_exige for cle, type_exige in (
        ("ratchet_level", int), ("seuils", dict), ("echantillons", dict), ("historique", list),
    )):
        raise ValueError("État du cliquet incomplet")
    revision = etat.setdefault("revision", 0)
    if (type(revision) is not int or revision < 0 or etat["ratchet_level"] < 0
            or not all(_nombre(v) for v in etat["seuils"].values())
            or not all(isinstance(serie, list) and all(_nombre(v) for v in serie)
                       for serie in etat["echantillons"].values())):
        raise ValueError("Valeurs persistées du cliquet invalides")
    if revision and etat.get("sha256") != _empreinte(etat):
        raise ValueError("Empreinte du cliquet incorrecte")
    return etat


def lire(chemin: Path | None = None) -> dict[str, Any]:
    """Relit la révision valide la plus récente et conserve les seuils déjà prouvés."""
    chemin = ETAT if chemin is None else Path(chemin)
    valides = []
    invalide = False
    for source in (chemin, _copie(chemin)):
        try:
            valides.append(_lire_etat(source))
        except FileNotFoundError:
            continue
        except (OSError, ValueError, OverflowError, RecursionError):
            invalide = True
    if valides:
        return max(valides, key=lambda etat: (etat["ratchet_level"], etat["revision"]))
    if invalide:
        raise ValueError("Aucune copie valide du cliquet 3D ; seuils non réinitialisés")
    return {"schema": SCHEMA, "ratchet_level": 0, "revision": 0, "seuils": {}, "echantillons": {}, "historique": []}


@contextmanager
def _verrou(chemin: Path):
    chemin.parent.mkdir(parents=True, exist_ok=True)
    with chemin.with_suffix(chemin.suffix + ".lock").open("a+b") as flux:
        if os.name == "nt":
            import msvcrt

            if os.fstat(flux.fileno()).st_size == 0:
                flux.write(b"\0")
                flux.flush()
            flux.seek(0)
            msvcrt.locking(flux.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl

            fcntl.flock(flux.fileno(), fcntl.LOCK_EX)
        yield


def _ecrire(etat: dict[str, Any], chemin: Path) -> None:
    chemin.parent.mkdir(parents=True, exist_ok=True)
    descripteur, provisoire = tempfile.mkstemp(dir=str(chemin.parent), prefix=chemin.name, suffix=".tmp")
    try:
        with os.fdopen(descripteur, "w", encoding="utf-8") as flux:
            json.dump(etat, flux, ensure_ascii=False, indent=1, allow_nan=False)
            flux.flush()
            os.fsync(flux.fileno())
        os.replace(provisoire, chemin)
    finally:
        if os.path.exists(provisoire):
            os.unlink(provisoire)


def _publier(etat: dict[str, Any], chemin: Path) -> None:
    etat["revision"] += 1
    etat["sha256"] = _empreinte(etat)
    _ecrire(etat, _copie(chemin))
    _ecrire(etat, chemin)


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


def consigner(mesures: dict[str, float], chemin: Path | None = None, *,
             livraison: str | None = None) -> dict[str, Any]:
    """Consigne au plus une observation par empreinte de livraison et par seuil."""
    chemin = ETAT if chemin is None else Path(chemin)
    with _verrou(chemin):
        etat = lire(chemin)
        identites = etat.setdefault("livraisons_identifiees", {})
        nouvelles = etat.setdefault("nouvelles_mesures", {})
        modifie = False
        for cle, mesure in mesures.items():
            if cle not in BASE or not _nombre(mesure) or not respecte(cle, mesure, etat):
                continue
            if livraison is not None:
                if cle not in identites:
                    # Les anciennes observations sans empreinte ne prouvent pas des livraisons distinctes.
                    identites[cle] = []
                    etat["echantillons"][cle] = []
                if livraison in identites[cle]:
                    continue
                identites[cle].append(livraison)
            elif cle in identites:
                continue
            serie = etat["echantillons"].setdefault(cle, [])
            serie.append(float(mesure))
            del serie[:-ECHANTILLONS_GARDES]
            nouvelles[cle] = True
            modifie = True
        if modifie:
            _publier(etat, chemin)
        return etat


def resserrer(chemin: Path | None = None, maintenant: float | None = None) -> list[dict[str, Any]]:
    """Rapproche chaque seuil du niveau que les livraisons acceptées ont prouvé. Rend les mouvements réels."""
    chemin = ETAT if chemin is None else Path(chemin)
    with _verrou(chemin):
        return _resserrer(chemin, maintenant)


def _resserrer(chemin: Path, maintenant: float | None) -> list[dict[str, Any]]:
    etat = lire(chemin)
    mouvements = []
    nouvelles = etat.get("nouvelles_mesures", {})
    for cle, (sens, _, _) in BASE.items():
        serie = etat["echantillons"].get(cle) or []
        if cle in FIXES or not nouvelles.get(cle) or len(serie) < LIVRAISONS_MINIMALES:
            continue
        actuel = valeur(cle, etat)
        # Toutes les livraisons de la fenêtre doivent encore satisfaire le seuil proposé.
        prouve = max(serie) if sens == "max" else min(serie)
        candidat = actuel + PART_DU_CHEMIN * (prouve - actuel)
        if _plus_strict(sens, actuel, candidat) == actuel:
            continue          # le niveau prouvé n'est pas plus strict que le seuil : rien à resserrer
        etat["seuils"][cle] = candidat
        del nouvelles[cle]
        mouvement = {"cle": cle, "sens": sens, "avant": actuel, "apres": candidat, "niveau_prouve": prouve,
                     "livraisons": len(serie),
                     "date": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(maintenant))}
        mouvements.append(mouvement)
        etat["historique"].append(mouvement)
    if mouvements:
        etat["ratchet_level"] = int(etat.get("ratchet_level", 0)) + len(mouvements)
        _publier(etat, chemin)
    return mouvements


def tableau(etat: dict[str, Any] | None = None) -> dict[str, Any]:
    """Tous les seuils avec leur valeur effective et leur origine, pour le rapport d'un verdict."""
    etat = etat if etat is not None else lire()
    return {"ratchet_level": int(etat.get("ratchet_level", 0)),
            "seuils": {cle: {"sens": sens, "base": base, "valeur": valeur(cle, etat), "origine": origine,
                             "resserrable": cle not in FIXES,
                             "livraisons": len(etat["echantillons"].get(cle) or [])}
                       for cle, (sens, base, origine) in sorted(BASE.items())}}
