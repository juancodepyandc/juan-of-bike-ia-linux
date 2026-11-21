"""Lancer les instruments du juge sur un livrable : chacun une fois, et aucune panne avalée.

Un instrument MESURE (voir `solidite.py`) ; le verdict confronte ensuite ces mesures à la demande. Entre les deux,
ce module ne fait qu'une chose : appeler chaque instrument utile avec ce dont il a besoin (le fichier, et selon
le cas la référence détourée, la vérité terrain ou la cote réelle), et rendre tous les rapports ensemble.

Une panne d'instrument est un rapport `mesurable: false` qui porte son motif : elle ne devient jamais une mesure
absente qu'on pourrait prendre pour « rien à signaler ». Un instrument qui n'existe pas encore dans cette version
se dit de la même façon.
"""
from __future__ import annotations

import importlib
import time
import traceback
from pathlib import Path
from typing import Any, Callable

SCHEMA = "aurora.juge-3d.mesures.v1"

# nom → (module, ce dont l'instrument a besoin en plus du fichier). L'ordre est celui de l'exécution : les
# instruments de géométrie d'abord, ceux qui chargent les textures ensuite.
INSTRUMENTS: dict[str, tuple[str, tuple[str, ...]]] = {
    "fichier": ("juge_3d.fichier", ()),
    "solidite": ("juge_3d.solidite", ()),
    "impression": ("juge_3d.impression", ()),
    "texture": ("juge_3d.texture", ()),
    "rig": ("juge_3d.rig", ()),
    "mouvement": ("juge_3d.mouvement", ()),
    "fidelite": ("juge_3d.fidelite", ("reference",)),
    "verite": ("juge_3d.verite", ("verite",)),
}


def _non_mesurable(motif: str, **plus: Any) -> dict[str, Any]:
    return {"mesurable": False, "motif": motif, **plus}


def mesurer(nom: str, livrable: str | Path, *, reference: str | Path | None = None,
            verite: str | Path | None = None, plus_grande_dimension_mm: float | None = None) -> dict[str, Any]:
    """Rapport d'UN instrument. Toute panne est rendue comme un rapport non mesurable, avec sa trace."""
    if nom not in INSTRUMENTS:
        return _non_mesurable("instrument inconnu : %s" % nom)
    module_nom, besoins = INSTRUMENTS[nom]
    fournis = {"reference": reference, "verite": verite}
    for besoin in besoins:
        if not fournis.get(besoin):
            return _non_mesurable("l'instrument %s a besoin de : %s (non fourni)" % (nom, besoin), manque=besoin)
    debut = time.monotonic()
    try:
        module = importlib.import_module(module_nom)
    except ImportError as erreur:
        return _non_mesurable("instrument absent de cette version : %s" % erreur, absent=True)
    try:
        if nom == "fidelite":
            rapport = module.mesurer(livrable, reference)
        elif nom == "verite":
            rapport = module.mesurer(livrable, verite)
        elif nom == "impression":
            rapport = module.mesurer(livrable, plus_grande_dimension_mm=plus_grande_dimension_mm)
        else:
            rapport = module.mesurer(livrable)
    except Exception as erreur:  # noqa: BLE001 - la panne d'un instrument est un résultat, rapporté avec sa trace
        rapport = _non_mesurable("panne de l'instrument %s : %s: %s" % (nom, type(erreur).__name__, erreur),
                                 panne=True, trace=traceback.format_exc(limit=6))
    if not isinstance(rapport, dict):
        rapport = _non_mesurable("l'instrument %s n'a pas rendu de rapport" % nom, panne=True)
    rapport.setdefault("mesurable", False)
    rapport["duree_s"] = round(time.monotonic() - debut, 2)
    return rapport


def mesurer_tout(livrable: str | Path, *, reference: str | Path | None = None, verite: str | Path | None = None,
                 plus_grande_dimension_mm: float | None = None, instruments: list[str] | None = None,
                 dire: Callable[[str], None] | None = None) -> dict[str, Any]:
    """Rapports de tous les instruments demandés (tous par défaut), dans l'ordre de `INSTRUMENTS`."""
    livrable = Path(livrable)
    voulus = [n for n in INSTRUMENTS if instruments is None or n in instruments]
    sortie: dict[str, Any] = {"schema": SCHEMA, "fichier": str(livrable), "instruments": {}}
    if not livrable.is_file():
        motif = "fichier absent : %s" % livrable
        sortie["instruments"] = {n: _non_mesurable(motif) for n in voulus}
        return sortie
    for nom in voulus:
        if dire:
            dire("mesure : %s" % nom)
        sortie["instruments"][nom] = mesurer(nom, livrable, reference=reference, verite=verite,
                                             plus_grande_dimension_mm=plus_grande_dimension_mm)
    return sortie


def lire(rapports: dict[str, Any], chemin: str) -> Any:
    """Valeur d'une mesure par son chemin pointé (« solidite.morceaux.part_aire_flottante »). `None` si une
    étape manque ou si l'instrument (ou la section) se déclare non mesurable : une absence n'est jamais un zéro."""
    instrument, _, reste = chemin.partition(".")
    noeud: Any = (rapports.get("instruments") or rapports).get(instrument)
    if not isinstance(noeud, dict) or noeud.get("mesurable") is False:
        return None
    for cle in reste.split(".") if reste else []:
        if isinstance(noeud, dict) and noeud.get("mesurable") is False:
            return None
        if isinstance(noeud, dict) and cle in noeud:
            noeud = noeud[cle]
        elif isinstance(noeud, list) and cle.lstrip("-").isdigit() and -len(noeud) <= int(cle) < len(noeud):
            noeud = noeud[int(cle)]
        else:
            return None
    return noeud
