"""Garder le meilleur de plusieurs essais d'une génération refusée.

Quand le juge refuse une livraison pour un défaut qui dépend du tirage, le pipeline regénère. Jusqu'au 21/11/2026
il purgeait l'essai refusé (en n'en copiant que les GLB de la racine) et livrait le DERNIER essai, même pire que
les précédents : « jeter le meilleur d'hier pour un pire demain » a déjà coûté un excellent maillage.

Ici chaque essai refusé est mis de côté ENTIER (un renommage de dossier, sans copie) avec le nombre de contrôles
qu'il manque. À la fin, si aucun essai n'est accepté, celui qui manque le moins de contrôles reprend la place du
dossier du run : ses chemins restent valides, et le résultat rendu est le sien. Rien n'est supprimé.
"""
from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

RESULTAT = "resultat_essai.json"


def _manques(resultat: dict[str, Any]) -> int | None:
    """Nombre de contrôles manqués d'un résultat du pipeline ; None quand le juge mesuré n'a rien compté."""
    valeur = resultat.get("controles_manques")
    return int(valeur) if isinstance(valeur, int) and not isinstance(valeur, bool) else None


def archiver(dossier_run: str | Path, numero: int, resultat: dict[str, Any]) -> dict[str, Any] | None:
    """Met de côté le dossier d'un essai refusé et rend sa fiche (numéro, contrôles manqués, emplacement).

    Le dossier est renommé sous `essais_<run>/essai<N>_manques<K>/` à côté du run ; un dossier vide le remplace
    pour l'essai suivant. `None` si le dossier du run n'existe pas (rien à garder).
    """
    dossier_run = Path(dossier_run)
    if not dossier_run.is_dir():
        return None
    manques = _manques(resultat)
    nom = "essai%d_manques%s" % (numero, "xx" if manques is None else manques)
    archive = dossier_run.parent / ("essais_" + dossier_run.name) / nom
    archive.parent.mkdir(parents=True, exist_ok=True)
    if archive.exists():
        shutil.rmtree(archive)                      # un essai rejoué sous le même numéro remplace l'ancien
    shutil.move(str(dossier_run), str(archive))
    (archive / RESULTAT).write_text(json.dumps(resultat, ensure_ascii=False, default=str), encoding="utf-8")
    dossier_run.mkdir(parents=True, exist_ok=True)
    return {"numero": numero, "controles_manques": manques, "dossier": str(archive)}


def meilleur(essais: list[dict[str, Any]], dernier: dict[str, Any]) -> dict[str, Any] | None:
    """La fiche de l'essai archivé qui manque STRICTEMENT moins de contrôles que le dernier, s'il y en a un.

    Un essai dont le juge n'a rien compté ne se compare pas : il n'est jamais préféré, et le dernier essai n'est
    remplacé que s'il a lui-même un compte.
    """
    compte_du_dernier = _manques(dernier)
    comparables = [e for e in essais if e.get("controles_manques") is not None]
    if not comparables or compte_du_dernier is None:
        return None
    choix = min(comparables, key=lambda e: (e["controles_manques"], e["numero"]))
    return choix if choix["controles_manques"] < compte_du_dernier else None


def restaurer(dossier_run: str | Path, numero_du_dernier: int, dernier: dict[str, Any],
              essais: list[dict[str, Any]]) -> dict[str, Any]:
    """Si un essai archivé est meilleur que le dernier, il reprend la place du dossier du run et son résultat est
    rendu (avec la mention de l'échange) ; le dernier essai est archivé à son tour. Sinon le dernier résultat est
    rendu tel quel."""
    choix = meilleur(essais, dernier)
    if choix is None:
        return dernier
    dossier_run = Path(dossier_run)
    archive = Path(choix["dossier"])
    try:
        fiche = json.loads((archive / RESULTAT).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return dernier                               # fiche illisible : on ne livre pas un essai qu'on ne sait pas décrire
    archiver(dossier_run, numero_du_dernier, dernier)
    shutil.rmtree(dossier_run, ignore_errors=True)   # le dossier vide laissé par l'archivage
    shutil.move(str(archive), str(dossier_run))
    (dossier_run / RESULTAT).unlink(missing_ok=True)
    fiche["essai_retenu"] = {"numero": choix["numero"], "controles_manques": choix["controles_manques"],
                             "dernier_essai": {"numero": numero_du_dernier, "controles_manques": _manques(dernier)},
                             "motif": "meilleur essai gardé : il manque moins de contrôles que le dernier"}
    return fiche
