"""Mettre un GLB à l'échelle réelle demandée, sans toucher à sa géométrie.

glTF compte en mètres. Un modèle reconstruit sort à une taille arbitraire (une boîte d'environ une unité) : dans
un moteur de jeu il mesure un mètre quel que soit le sujet, et un fichier d'impression n'a pas sa cote. Quand la
demande donne une dimension (« 15 cm de haut »), le fichier livré doit la porter.

L'échelle est appliquée par un nœud racine ajouté à la scène, qui porte le facteur : positions, coordonnées de
texture, peau, animations et textures restent octet pour octet ce qu'elles étaient, et l'opération se rejoue sans
s'accumuler (le nœud d'échelle existant est remplacé, pas empilé). La dimension obtenue est remesurée.

    python echelle_reelle.py FICHIER.glb --cote hauteur=0.15 [--sortie SORTIE.glb]
"""
from __future__ import annotations

import argparse
import json
import os
import tempfile
from pathlib import Path
from typing import Any

import numpy as np

SCHEMA = "aurora.echelle-reelle.v1"
NOEUD = "echelle_reelle"
AXES = {"largeur": 0, "hauteur": 1, "profondeur": 2}      # convention glTF : X largeur, Y vertical, Z profondeur
TOLERANCE = 1e-4                                          # écart relatif admis à la vérification (arrondis float32)


def etendue(fichier: str | Path) -> np.ndarray | None:
    """Étendue du fichier sur les trois axes, dans son unité (le mètre). None si rien n'est mesurable."""
    from juge_3d import maillage

    lu = maillage.lire(fichier)
    return None if len(lu.sommets) == 0 or len(lu.faces) == 0 else np.ptp(lu.sommets[np.unique(lu.faces)], axis=0)


def _dimension(mesure: np.ndarray, axe: str) -> float:
    return float(mesure[AXES[axe]]) if axe in AXES else float(mesure.max())


def appliquer(fichier: str | Path, cote_m: dict[str, float], sortie: str | Path | None = None) -> dict[str, Any]:
    """Met le fichier à la cote demandée : {"hauteur": 0.15}, {"largeur": …}, {"profondeur": …} ou
    {"plus_grande": …}. Rend ce qui a été mesuré avant et après, le facteur, et le motif quand rien n'est fait."""
    from monde import animation_gltf, glb_lecture

    fichier = Path(fichier)
    cible = Path(sortie) if sortie else fichier
    rapport: dict[str, Any] = {"schema": SCHEMA, "fichier": str(fichier), "sortie": None, "modifie": False,
                               "cote_m": dict(cote_m or {})}
    if fichier.suffix.lower() != ".glb" or not fichier.is_file():
        rapport["motif"] = "seul un fichier GLB existant est mis à l'échelle"
        return rapport
    if not isinstance(cote_m, dict) or len(cote_m) != 1:
        rapport["motif"] = "une seule cote attendue, sur un axe"
        return rapport
    axe, attendue = next(iter(cote_m.items()))
    if not isinstance(attendue, (int, float)) or not attendue > 0:
        rapport["motif"] = "cote non positive"
        return rapport
    avant = etendue(fichier)
    if avant is None or not _dimension(avant, axe) > 0:
        rapport["motif"] = "étendue du fichier non mesurable sur cet axe"
        return rapport
    mesuree = _dimension(avant, axe)
    facteur = float(attendue) / mesuree
    rapport.update({"axe": axe, "avant_m": round(mesuree, 6), "facteur": facteur})
    if abs(facteur - 1.0) <= TOLERANCE:
        rapport.update({"apres_m": round(mesuree, 6), "motif": "le fichier est déjà à la cote"})
        return rapport
    gltf, binaire = glb_lecture.lire(fichier)
    scene = gltf["scenes"][int(gltf.get("scene", 0))]
    racines = list(scene.get("nodes", []))
    noeuds = gltf.setdefault("nodes", [])
    seul = noeuds[racines[0]] if len(racines) == 1 else None
    if seul is not None and seul.get("name") == NOEUD and "mesh" not in seul and "matrix" not in seul:
        # Déjà mis à l'échelle une fois : le facteur se compose dans le même nœud, sans en empiler un second.
        ancien = seul.get("scale", [1.0, 1.0, 1.0])
        seul["scale"] = [float(v) * facteur for v in ancien]
    else:
        noeuds.append({"name": NOEUD, "scale": [facteur, facteur, facteur], "children": racines})
        scene["nodes"] = [len(noeuds) - 1]
    descripteur, provisoire = tempfile.mkstemp(dir=str(cible.parent), prefix=cible.stem + ".", suffix=".provisoire.glb")
    os.close(descripteur)
    try:
        animation_gltf._ecrire(Path(provisoire), gltf, binaire)
        apres = etendue(provisoire)
        obtenue = None if apres is None else _dimension(apres, axe)
        rapport["apres_m"] = None if obtenue is None else round(obtenue, 6)
        if obtenue is None or abs(obtenue / float(attendue) - 1.0) > TOLERANCE:
            rapport["motif"] = "la cote obtenue ne correspond pas : fichier laissé intact"
            return rapport
        os.replace(provisoire, cible)
    finally:
        if os.path.exists(provisoire):
            os.unlink(provisoire)
    rapport.update({"modifie": True, "sortie": str(cible)})
    return rapport


def main(arguments: list[str] | None = None) -> int:
    a = argparse.ArgumentParser(description="Mettre un GLB à l'échelle réelle demandée")
    a.add_argument("fichier")
    a.add_argument("--cote", required=True, help="axe=mètres, par exemple hauteur=0.15 (axes : %s, plus_grande)" % ", ".join(AXES))
    a.add_argument("--sortie")
    args = a.parse_args(arguments)
    axe, _, valeur = args.cote.partition("=")
    rapport = appliquer(args.fichier, {axe.strip(): float(valeur)}, args.sortie)
    print(json.dumps(rapport, ensure_ascii=False, indent=1))
    return 0 if rapport.get("modifie") or "déjà" in str(rapport.get("motif")) else 2


if __name__ == "__main__":
    raise SystemExit(main())
