"""Donner un nom à chaque objet d'un GLB qui n'en porte pas.

Dans un logiciel de film ou un moteur de jeu, un nœud, un maillage, un matériau ou une animation se choisit par
son nom. Mesuré le 21/11/2026 (`juge_3d.fichier`) : le matériau des livraisons n'en portait aucun. Un objet sans
nom reçoit ici celui de sa famille et de son rang (« matiere_0 », « noeud_2 », « maillage_0 », « animation_0 ») ;
deux matériaux de même nom sont départagés par leur rang. Un nom existant n'est jamais remplacé.

Seul le texte JSON du fichier change : le tampon binaire (géométrie, textures, animations) est recopié tel quel,
et le module le vérifie avant de remplacer l'original.
"""
from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Any

SCHEMA = "aurora.fichier-nomme.v1"
# famille glTF → préfixe du nom donné
FAMILLES = {"nodes": "noeud", "meshes": "maillage", "materials": "matiere", "animations": "animation"}


def nommer(source: str | Path, sortie: str | Path | None = None) -> dict[str, Any]:
    """Nomme les objets sans nom de `source` (ou écrit `sortie`). Rend ce qui a été nommé, ou le motif quand rien
    ne l'a été. Ne lève jamais d'exception sur un fichier."""
    from monde import animation_gltf, glb_lecture

    source = Path(source)
    cible = Path(sortie) if sortie else source
    rapport: dict[str, Any] = {"schema": SCHEMA, "fichier": str(source), "sortie": None, "modifie": False}
    if source.suffix.lower() != ".glb" or not source.is_file():
        rapport["motif"] = "seul un fichier GLB existant est nommé"
        return rapport
    try:
        gltf, binaire = glb_lecture.lire(source)
    except Exception as erreur:  # noqa: BLE001 - un fichier illisible est rapporté, jamais levé
        rapport["motif"] = "fichier non lu : %s: %s" % (type(erreur).__name__, erreur)
        return rapport
    nommes: dict[str, list[str]] = {}
    for famille, prefixe in FAMILLES.items():
        objets = gltf.get(famille)
        if not isinstance(objets, list):
            continue
        pris = {o.get("name") for o in objets if isinstance(o, dict) and isinstance(o.get("name"), str) and o["name"]}
        for rang, objet in enumerate(objets):
            if not isinstance(objet, dict) or (isinstance(objet.get("name"), str) and objet["name"].strip()):
                continue
            nom = "%s_%d" % (prefixe, rang)
            while nom in pris:                        # un nom déjà porté par un autre objet de la famille
                nom += "_"
            objet["name"] = nom
            pris.add(nom)
            nommes.setdefault(famille, []).append(nom)
    # Deux matériaux de même nom se confondent à l'import : le second et les suivants prennent leur rang.
    materiaux = gltf.get("materials") if isinstance(gltf.get("materials"), list) else []
    vus: dict[str, int] = {}
    departages = []
    for rang, m in enumerate(materiaux):
        if not isinstance(m, dict) or not isinstance(m.get("name"), str):
            continue
        if m["name"] in vus:
            nouveau = "%s_%d" % (m["name"], rang)
            while nouveau in vus:
                nouveau += "_"
            departages.append({"rang": rang, "ancien": m["name"], "nouveau": nouveau})
            m["name"] = nouveau
        vus[m["name"]] = rang
    rapport["nommes"] = nommes
    rapport["departages"] = departages
    if not nommes and not departages:
        rapport["motif"] = "tous les objets portent déjà un nom"
        return rapport
    cible.parent.mkdir(parents=True, exist_ok=True)
    descripteur, provisoire = tempfile.mkstemp(dir=str(cible.parent), prefix=cible.stem + ".", suffix=".provisoire.glb")
    os.close(descripteur)
    try:
        animation_gltf._ecrire(Path(provisoire), gltf, binaire)
        relu, relu_binaire = glb_lecture.lire(provisoire)
        sans_noms = lambda g: json.dumps(_sans_les_noms(g), sort_keys=True)  # noqa: E731
        origine, _ = glb_lecture.lire(source)
        if bytes(relu_binaire[:len(binaire)]) != bytes(binaire) or sans_noms(relu) != sans_noms(origine):
            rapport["motif"] = "le fichier récrit diffère par autre chose que des noms : original gardé"
            return rapport
        os.replace(provisoire, cible)
        rapport.update({"modifie": True, "sortie": str(cible)})
    except Exception as erreur:  # noqa: BLE001 - écriture en panne : l'original reste intact
        rapport["motif"] = "écriture ou vérification interrompue, original gardé : %s: %s" % (
            type(erreur).__name__, erreur)
    finally:
        if os.path.exists(provisoire):
            os.unlink(provisoire)
    return rapport


def _sans_les_noms(gltf: dict) -> dict:
    """Le document sans les noms des quatre familles nommées ici, pour comparer tout le reste."""
    copie = json.loads(json.dumps(gltf))
    for famille in FAMILLES:
        for objet in copie.get(famille) or []:
            if isinstance(objet, dict):
                objet.pop("name", None)
    return copie
