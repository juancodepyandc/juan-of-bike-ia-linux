"""Instrument « envers » : part de la surface visible que l'on voit par l'envers d'une coque, et contraste des
taches que cela produit dans un afficheur qui dessine les faces arrière.

Les maillages générés sont souvent des coques minces à deux feuillets. Là où le feuillet extérieur est orienté
vers l'intérieur, sa texture porte la couleur du dedans : un afficheur conforme à glTF (`doubleSided: false`)
l'élimine et montre le feuillet voisin, un afficheur qui dessine les deux côtés montre une tache. La mesure et
la réparation sont celles de `faces_retournees` (observation depuis 64 directions de la spirale de Fibonacci,
feuillet voisin rendu avec élimination des faces arrière) ; ici rien n'est écrit.

    python -m juge_3d.envers modele.glb
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any


def mesurer(chemin: str | Path, resolution: int | None = None) -> dict[str, Any]:
    import faces_retournees

    r = faces_retournees.reparer(chemin, None, resolution)
    sortie: dict[str, Any] = {"schema": "aurora.juge-3d.envers.v1", "fichier": str(chemin),
                              "mesurable": not r.get("pannes"), "pannes": r.get("pannes", [])}
    for cle in ("part_aire_vue", "part_aire_vue_retournee", "faces_retournees", "texels_acceptes",
                "texels_sans_feuillet_voisin", "ecart_couleur_delta_e", "resolution_des_vues", "duree_s"):
        if cle in r:
            sortie[cle] = r[cle]
    sortie["definitions"] = {
        "part_aire_vue_retournee": "aire des faces vues plus souvent par l'envers que par l'endroit, sur l'aire "
                                   "vue de l'extérieur",
        "ecart_couleur_delta_e": "ΔE CIE76 entre la couleur de la face retournée et celle de l'autre côté de la "
                                 "coque au même point ; part_perceptible : au-delà de 2,3 (seuil juste perceptible)"}
    return sortie


if __name__ == "__main__":
    print(json.dumps(mesurer(sys.argv[1]), ensure_ascii=False, indent=1))
