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


def ensembles(fichier: str | Path) -> list[np.ndarray]:
    """Étendue (trois axes) de chaque ensemble du fichier séparé des autres par du vide.

    Deux morceaux (composantes connexes après soudure) font partie du même ensemble quand ils se touchent,
    directement ou par une chaîne d'autres morceaux, avec la définition du contact du juge (`juge_3d.solidite` :
    points répartis sur les surfaces, contact à `CONTACT_RELATIF` de la diagonale ou deux pas d'échantillonnage).
    Les pieds d'une chaise touchent son assise ; trois chaises posées côte à côte font trois ensembles."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    from scipy.spatial import cKDTree

    from juge_3d import maillage, solidite

    lu = maillage.lire(fichier)
    if len(lu.faces) == 0:
        return []
    soude = maillage.souder(lu)
    if len(soude.faces) == 0:
        return []
    n = len(soude.sommets)
    aretes = solidite._aretes(soude.faces, soude.sommets)["aretes"]
    _, etiquette = connected_components(coo_matrix((np.ones(len(aretes), np.int8), (aretes[:, 0], aretes[:, 1])),
                                                   shape=(n, n)), directed=False)
    _, morceau_face = np.unique(etiquette[soude.faces[:, 0]], return_inverse=True)
    morceau_face = morceau_face.reshape(-1)
    nombre = int(morceau_face.max()) + 1
    diagonale = float(np.linalg.norm(np.ptp(soude.sommets, axis=0)))
    if nombre > 1:
        aire_faces = maillage.aires(soude)
        aire = float(aire_faces.sum())
        par_face = np.maximum(1, np.ceil(aire_faces / max(aire, 1e-300) * solidite.POINTS_DE_SURFACE)).astype(np.int64)
        face, points = solidite._points_sur_faces(soude.triangles, par_face)
        pas = float(np.sqrt(aire / len(points)))
        contact = max(solidite.CONTACT_RELATIF * diagonale, 2.0 * pas)
        paires = cKDTree(points).query_pairs(contact, output_type="ndarray")
        a, b = morceau_face[face[paires[:, 0]]], morceau_face[face[paires[:, 1]]]
        autre = a != b
        _, ensemble = connected_components(coo_matrix((np.ones(int(autre.sum()), np.int8), (a[autre], b[autre])),
                                                      shape=(nombre, nombre)), directed=False)
        ensemble_face = ensemble[morceau_face]
    else:
        ensemble_face = np.zeros(len(soude.faces), np.int64)
    sortie = []
    for k in np.unique(ensemble_face):
        points_k = soude.sommets[np.unique(soude.faces[ensemble_face == k])]
        sortie.append(np.ptp(points_k, axis=0))
    return sortie


def appliquer(fichier: str | Path, cote_m: dict[str, float], sortie: str | Path | None = None, *,
              exemplaires: int = 1) -> dict[str, Any]:
    """Met le fichier à la cote demandée : {"hauteur": 0.15}, {"largeur": …}, {"profondeur": …} ou
    {"plus_grande": …}. Rend ce qui a été mesuré avant et après, le facteur, et le motif quand rien n'est fait.

    La cote est celle d'UN sujet. Quand la demande en veut plusieurs exemplaires (« trois chaises larges de 50 cm »)
    et que le fichier les porte côte à côte, l'emprise du fichier est celle du groupe : la dimension mesurée est celle
    d'un exemplaire (médiane des `ensembles` séparés par du vide), et le facteur s'applique au fichier entier. Si le
    fichier ne montre pas autant d'ensembles que d'exemplaires (des exemplaires qui se touchent, un débris), la cote
    d'un exemplaire n'y est pas mesurable : rien n'est fait et le motif le dit."""
    from monde import animation_gltf, glb_lecture

    fichier = Path(fichier)
    cible = Path(sortie) if sortie else fichier
    rapport: dict[str, Any] = {"schema": SCHEMA, "fichier": str(fichier), "sortie": None, "modifie": False,
                               "cote_m": dict(cote_m or {})}
    exemplaires = int(exemplaires) if isinstance(exemplaires, int) and not isinstance(exemplaires, bool) else 1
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
    if exemplaires > 1:
        separes = ensembles(fichier)
        rapport["exemplaires"] = {"demandes": exemplaires, "ensembles_separes": len(separes),
                                  "dimensions_m": [round(_dimension(e, axe), 6) for e in separes][:64]}
        if len(separes) != exemplaires:
            rapport["motif"] = ("la cote vaut pour un exemplaire ; le fichier montre %d ensemble(s) séparé(s) par du "
                                "vide pour %d exemplaires demandés : la dimension d'un exemplaire n'y est pas "
                                "mesurable, échelle non appliquée" % (len(separes), exemplaires))
            return rapport
        mesuree = float(np.median([_dimension(e, axe) for e in separes]))
        if not mesuree > 0:
            rapport["motif"] = "dimension d'un exemplaire non mesurable sur cet axe"
            return rapport
    facteur = float(attendue) / mesuree
    rapport.update({"axe": axe, "avant_m": round(mesuree, 6), "facteur": facteur})
    if exemplaires > 1:
        rapport["portee"] = "un exemplaire (médiane des %d ensembles séparés), facteur appliqué au fichier" % exemplaires
    if abs(facteur - 1.0) <= TOLERANCE:
        rapport.update({"apres_m": round(mesuree, 6), "motif": "le fichier est déjà à la cote"})
        return rapport
    dimension_fichier = _dimension(avant, axe)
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
        # l'échelle est uniforme : la dimension d'un exemplaire suit celle du fichier, au même facteur
        obtenue = None if apres is None else _dimension(apres, axe) * mesuree / dimension_fichier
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


def _emprise(fichier: str | Path) -> tuple[np.ndarray, np.ndarray] | None:
    """Coins bas et haut de la boîte du fichier tel qu'il s'affiche. None si rien n'est mesurable."""
    from juge_3d import maillage

    lu = maillage.lire(fichier)
    if len(lu.sommets) == 0 or len(lu.faces) == 0:
        return None
    points = lu.sommets[np.unique(lu.faces)]
    return points.min(axis=0), points.max(axis=0)


def poser_au_sol(fichier: str | Path, sortie: str | Path | None = None) -> dict[str, Any]:
    """Pose le modèle sur le sol, à l'origine : son point le plus bas à y = 0, le centre de son emprise à x = z = 0.

    Un modèle reconstruit sort centré sur l'origine (mesuré le 21/11/2026 par `juge_3d.fichier` : point le plus bas
    à −0,5 fois la hauteur sur toutes les livraisons). Posé dans une scène ou un moteur de jeu, il s'enfonce à
    mi-hauteur dans le sol ; les personnages professionnels de référence sont posés sur y = 0 (CesiumMan,
    RiggedFigure : 0 ; Fox : −0,0015). Comme pour l'échelle, seul le nœud racine change : la géométrie, la peau et
    les animations restent octet pour octet, et l'opération se rejoue sans s'accumuler.
    """
    from monde import animation_gltf, glb_lecture

    fichier = Path(fichier)
    cible = Path(sortie) if sortie else fichier
    rapport: dict[str, Any] = {"schema": SCHEMA, "fichier": str(fichier), "sortie": None, "modifie": False}
    if fichier.suffix.lower() != ".glb" or not fichier.is_file():
        rapport["motif"] = "seul un fichier GLB existant est posé au sol"
        return rapport
    boite = _emprise(fichier)
    if boite is None:
        rapport["motif"] = "étendue du fichier non mesurable"
        return rapport
    bas, haut = boite
    taille = float((haut - bas).max())
    if not taille > 0:
        rapport["motif"] = "fichier sans étendue"
        return rapport
    deplacement = np.array([-0.5 * (bas[0] + haut[0]), -bas[1], -0.5 * (bas[2] + haut[2])], dtype=np.float64)
    rapport.update({"plus_bas_avant": round(float(bas[1]), 6), "centre_avant": [round(float(-deplacement[0]), 6),
                                                                              round(float(-deplacement[2]), 6)]})
    if float(np.abs(deplacement).max()) <= TOLERANCE * taille:
        rapport["motif"] = "le modèle est déjà posé au sol, à l'origine"
        return rapport
    gltf, binaire = glb_lecture.lire(fichier)
    scene = gltf["scenes"][int(gltf.get("scene", 0))]
    racines = list(scene.get("nodes", []))
    noeuds = gltf.setdefault("nodes", [])
    seul = noeuds[racines[0]] if len(racines) == 1 else None
    if seul is not None and seul.get("name") == NOEUD and "mesh" not in seul and "matrix" not in seul:
        ancien = seul.get("translation", [0.0, 0.0, 0.0])
        seul["translation"] = [float(a) + float(d) for a, d in zip(ancien, deplacement)]
    else:
        noeuds.append({"name": NOEUD, "translation": [float(d) for d in deplacement], "children": racines})
        scene["nodes"] = [len(noeuds) - 1]
    descripteur, provisoire = tempfile.mkstemp(dir=str(cible.parent), prefix=cible.stem + ".", suffix=".provisoire.glb")
    os.close(descripteur)
    try:
        animation_gltf._ecrire(Path(provisoire), gltf, binaire)
        apres = _emprise(provisoire)
        if apres is None:
            rapport["motif"] = "fichier posé non mesurable : original gardé"
            return rapport
        bas2, haut2 = apres
        ecart = max(abs(float(bas2[1])), abs(0.5 * float(bas2[0] + haut2[0])), abs(0.5 * float(bas2[2] + haut2[2])))
        rapport["plus_bas_apres"] = round(float(bas2[1]), 6)
        if ecart > TOLERANCE * taille or abs(float((haut2 - bas2).max()) / taille - 1.0) > TOLERANCE:
            rapport["motif"] = "le modèle posé n'est pas à l'origine ou a changé de taille : original gardé"
            return rapport
        os.replace(provisoire, cible)
    finally:
        if os.path.exists(provisoire):
            os.unlink(provisoire)
    rapport.update({"modifie": True, "sortie": str(cible), "deplacement_m": [round(float(d), 6) for d in deplacement]})
    return rapport


def main(arguments: list[str] | None = None) -> int:
    a = argparse.ArgumentParser(description="Mettre un GLB à l'échelle réelle demandée, ou le poser au sol")
    a.add_argument("fichier")
    a.add_argument("--cote", help="axe=mètres, par exemple hauteur=0.15 (axes : %s, plus_grande)" % ", ".join(AXES))
    a.add_argument("--poser-au-sol", action="store_true", help="point le plus bas à y = 0, emprise centrée")
    a.add_argument("--sortie")
    args = a.parse_args(arguments)
    if not args.cote and not args.poser_au_sol:
        a.error("--cote ou --poser-au-sol")
    rapport: dict[str, Any] = {}
    if args.cote:
        axe, _, valeur = args.cote.partition("=")
        rapport = appliquer(args.fichier, {axe.strip(): float(valeur)}, args.sortie)
    if args.poser_au_sol:
        pose = poser_au_sol(args.sortie if args.cote and args.sortie and rapport.get("modifie") else args.fichier,
                            args.sortie)
        rapport = {"echelle": rapport, "sol": pose} if args.cote else pose
        print(json.dumps(rapport, ensure_ascii=False, indent=1))
        return 0 if pose.get("modifie") or "déjà" in str(pose.get("motif")) else 2
    print(json.dumps(rapport, ensure_ascii=False, indent=1))
    return 0 if rapport.get("modifie") or "déjà" in str(rapport.get("motif")) else 2


if __name__ == "__main__":
    raise SystemExit(main())
