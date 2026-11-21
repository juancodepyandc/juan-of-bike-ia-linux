"""Exigences et contrôles du juge général : la table que le verdict consulte.

Une EXIGENCE est un nom porté par la demande (`volume_ferme`, `rig_complet`, …). Elle rassemble des CONTRÔLES :
chacun lit une mesure d'un instrument et la compare à un seuil du registre `seuils`, déclaré avec son origine.
Ce module ne contient que la mécanique ; les contrôles eux-mêmes sont écrits dans `controles.py`, à côté des
mesures d'étalonnage qui fondent leurs seuils.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Callable

from juge_3d import mesures, seuils

Contexte = dict[str, Any]
Rapports = dict[str, Any]


@dataclass(frozen=True)
class Controle:
    """Un contrôle : une mesure comparée à un seuil du registre.

    `mesure` est un chemin pointé lu dans les rapports (`mesures.lire`), ou une fonction qui calcule la grandeur
    à partir des rapports et du contexte (elle rend `None` quand elle ne peut pas être mesurée).
    `applicable`, s'il existe, dit si le contrôle concerne cette demande ; sinon il est « sans objet ».
    """
    cle: str
    libelle: str
    mesure: str | Callable[[Rapports, Contexte], float | None]
    sens: str
    base: float
    origine: str
    instrument: str
    applicable: Callable[[Rapports, Contexte], bool] | None = None
    resserrable: bool = True       # faux : seuil de définition ou dépendant du contenu, hors du cliquet
    # Un contrôle dont l'INSTRUMENT a un biais connu informe sans refuser : la raison est écrite ici, et le
    # contrôle redevient décisif quand le biais est levé. Ce n'est pas un seuil relâché : la mesure et le seuil
    # restent affichés, c'est le droit de refuser qui est suspendu.
    avis: str | None = None

    def lire(self, rapports: Rapports, contexte: Contexte) -> float | None:
        valeur = self.mesure(rapports, contexte) if callable(self.mesure) else mesures.lire(rapports, self.mesure)
        if isinstance(valeur, bool):
            return 1.0 if valeur else 0.0
        if isinstance(valeur, (int, float)) and math.isfinite(valeur):
            return float(valeur)
        return None


# exigence → contrôles. Rempli par `exiger` : chaque famille de contrôles s'écrit à côté de son étalonnage.
EXIGENCES: dict[str, list[Controle]] = {}
# exigence → ce qu'il faut fournir en plus du fichier (référence détourée, vérité terrain…), pour le dire quand
# cela manque plutôt que de rendre un « non mesuré » sans explication.
BESOINS: dict[str, tuple[str, ...]] = {}


def exiger(exigence: str, *controles: Controle, besoins: tuple[str, ...] = ()) -> None:
    """Inscrit les contrôles d'une exigence et déclare leurs seuils au registre."""
    for c in controles:
        seuils.declarer(c.cle, c.sens, c.base, c.origine, c.resserrable)
    EXIGENCES.setdefault(exigence, []).extend(controles)
    if besoins:
        BESOINS[exigence] = tuple(dict.fromkeys(BESOINS.get(exigence, ()) + besoins))


def instruments_utiles(exigences: list[str]) -> list[str]:
    """Instruments à lancer pour juger ces exigences, dans l'ordre de `mesures.INSTRUMENTS`."""
    voulus = {c.instrument for e in exigences for c in EXIGENCES.get(e, [])}
    return [n for n in mesures.INSTRUMENTS if n in voulus]
