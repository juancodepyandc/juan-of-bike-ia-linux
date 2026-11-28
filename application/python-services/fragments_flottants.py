"""Retirer d'un GLB les fragments qui flottent à côté du sujet, sans toucher au reste du fichier.

Un générateur neuronal laisse parfois, autour du sujet, des éclats de surface séparés de lui par du vide : un
grain de quelques millimètres qui flotte près d'une épaule. Le juge les compte (`juge_3d.solidite`, fragments
flottants) et un sujet d'un seul tenant n'en admet aucun.

La réparation est exacte et ne dégrade rien : seuls les triangles des fragments sont ôtés de la liste d'indices
de leur primitive. Sommets, coordonnées de texture, textures, matériaux, peau, animations et extensions du
fichier restent octet pour octet ce qu'ils étaient — le fichier n'est ni relu ni réexporté par un outil tiers.

Ce n'est pas un nettoyeur aveugle. Une pièce qui pèse une part notable de la surface n'est pas un éclat : c'est
un morceau du sujet qui s'en est détaché, et le retirer mutilerait le modèle. Au-delà de `PART_MAXIMALE_DE_DEBRIS`
rien n'est retiré, et le rapport le dit. Les inclusions enfermées dans le corps ne sont jamais des débris : elles
sont reconnues pièce par pièce, et les débris d'un fichier qui porte aussi une inclusion partent quand même.

Rattacher (`rattacher`, 28/11/2026). Le défaut mesuré : le levier de mèche d'une lampe-tempête livrée (deux coques
de 3,5 × 15,6 × 12 mm, 0,22 % de la surface) flottait à 1,5 mm du corps, juste au-delà du contact du juge (0,5 %
de la diagonale) — une pièce DU SUJET, que le retrait aurait mutilé. La loi : une grappe de pièces flottantes
(pièces qui se touchent entre elles) séparée du corps par un écart petit devant elle-même et devant l'objet est
une pièce détachée par la reconstruction ; elle est TRANSLATÉE d'un bloc, du vecteur qui joint son point le plus
proche du corps au point du corps le plus proche, et elle touche. Rien n'est créé ni retiré : seules les positions
de ses sommets changent ; leurs normales, coordonnées de texture, poids et la texture restent. Une grappe loin du
corps (écart au-delà de `ECART_MAXIMAL_DE_RATTACHEMENT` de la diagonale, ou de `PART_DE_SA_TAILLE` de sa propre
étendue) n'est pas déplacée : c'est un débris ou un autre objet.

    python fragments_flottants.py ENTREE.glb [--sortie SORTIE.glb] [--rattacher]
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import tempfile
from pathlib import Path
from typing import Any

import numpy as np

SCHEMA = "aurora.fragments-flottants.v1"
# Étalonnage du 21/11/2026 : les débris mesurés sur les livraisons couvrent 0,009 % à 0,36 % de la surface ;
# des pièces légitimement séparées (panneaux d'un objet composé) en couvrent 27 %. Deux pour cent : cinq fois
# le pire débris mesuré, loin sous la plus petite pièce légitime.
PART_MAXIMALE_DE_DEBRIS = 0.02
COMPRESSIONS = ("KHR_draco_mesh_compression", "EXT_meshopt_compression")
# Rattachement (définitions) : quatre fois le contact du juge (0,5 % de la diagonale), et un écart qui reste petit
# devant la pièce elle-même — un levier posé à 1,5 mm d'une lampe de 21 cm (0,56 % de la diagonale, un dixième de
# sa propre taille) est tenu par le corps ; un objet voisin, séparé par plus du quart de sa taille, ne l'est pas.
ECART_MAXIMAL_DE_RATTACHEMENT = 0.02
PART_DE_SA_TAILLE = 0.25


def _classer(soude) -> dict[str, Any]:
    """Pièces du maillage soudé : morceau de chaque face, flottantes, incluses, comme `juge_3d.solidite.mesurer`
    les compte (mêmes instruments : contact par points de surface, vote d'enfermement sur les treize premières
    directions)."""
    from juge_3d import maillage as lecture
    from juge_3d import solidite

    aire_faces = lecture.aires(soude)
    diagonale = float(np.linalg.norm(np.ptp(soude.sommets, axis=0)))
    rapport, _ = solidite._morceaux(soude, solidite._aretes(soude.faces, soude.sommets), aire_faces, diagonale)
    morceau_face, flottant = rapport.pop("_morceau_face"), rapport.pop("_flottant")
    enferme = np.zeros(len(flottant), dtype=np.int64)
    vu = np.zeros(len(flottant), dtype=np.int64)
    if flottant.any():
        centre = 0.5 * (soude.sommets.max(axis=0) + soude.sommets.min(axis=0))
        rayon = float(np.linalg.norm(soude.sommets - centre, axis=1).max()) or 1.0
        resolution = solidite.RESOLUTION
        pixel_monde = 2.0 * rayon / (resolution - 1)
        for rang, d in enumerate(solidite.directions()):
            if rang >= 13:
                break
            face, pixel, profondeur = solidite._tramer(soude.triangles, d, centre, rayon, resolution)
            if len(face):
                solidite._voter_l_inclusion(face, pixel, profondeur, morceau_face, flottant, enferme, vu, resolution,
                                            1.5 * pixel_monde)
    inclus = flottant & (vu > 0) & (enferme >= vu - solidite.ENFERME_DIRECTIONS_MANQUEES)
    aire = np.bincount(morceau_face, weights=aire_faces, minlength=len(flottant))
    return {"morceau_face": morceau_face, "flottant": flottant & ~inclus, "inclus": inclus,
            "aire": aire, "aire_totale": float(aire_faces.sum()), "diagonale": diagonale,
            "contact": float(rapport.get("contact_relatif", solidite.CONTACT_RELATIF)) * diagonale}


def _faces_a_retirer(source: Path) -> tuple[np.ndarray, Any, dict[str, Any]]:
    """Masque, sur les faces lues dans l'ordre du fichier, de celles qui appartiennent à un débris flottant."""
    from juge_3d import maillage as lecture
    from juge_3d import solidite

    brut = lecture.lire(source)
    rapport: dict[str, Any] = {"faces": int(len(brut.faces))}
    retirer = np.zeros(len(brut.faces), dtype=bool)
    if len(brut.faces) == 0:
        return retirer, brut, rapport
    soude = lecture.souder(brut)
    mesure = solidite.mesurer(soude)
    morceaux = mesure.get("morceaux") or {}
    rapport.update({"fragments_flottants": int(morceaux.get("flottants", 0)),
                    "part_aire_flottante": float(morceaux.get("part_aire_flottante", 0.0)),
                    "inclusions": int(morceaux.get("inclus", 0))})
    if rapport["fragments_flottants"] == 0:
        return retirer, brut, rapport
    # Toute pièce séparée par du vide n'est pas un débris : les inclusions enfermées dans le corps sont reconnues
    # pièce par pièce (même vote que la mesure) et restent ; seuls les fragments flottants partent.
    classe = _classer(soude)
    flottantes = classe["flottant"][classe["morceau_face"]]
    origine = soude.origine if soude.origine is not None else np.arange(len(soude.faces))
    retirer[origine[flottantes]] = True
    # Les triangles d'aire nulle d'un fragment (pôles, arêtes repliées) ont été écartés par la soudure : ils
    # partent avec lui, sinon le débris laisserait derrière lui une primitive de triangles invisibles.
    du_fragment = np.zeros(len(soude.sommets), dtype=bool)
    du_fragment[soude.faces[flottantes].reshape(-1)] = True
    du_fragment[soude.faces[~flottantes].reshape(-1)] = False
    ecartees = np.ones(len(brut.faces), dtype=bool)
    ecartees[origine] = False
    if ecartees.any() and soude.soudure is not None:
        tous_du_fragment = du_fragment[soude.soudure[brut.faces[ecartees]]].all(axis=1)
        retirer[np.flatnonzero(ecartees)[tous_du_fragment]] = True
    return retirer, brut, rapport


def retirer(source: str | Path, sortie: str | Path | None = None) -> dict[str, Any]:
    """Ôte les triangles des débris flottants. Écrit `sortie` (ou remplace `source`) seulement si le fichier
    change ; rend ce qui a été mesuré, ce qui a été retiré, et le motif quand rien ne l'a été."""
    from monde import animation_gltf, glb_lecture

    source = Path(source)
    cible = Path(sortie) if sortie else source
    rapport: dict[str, Any] = {"schema": SCHEMA, "fichier": str(source), "sortie": None, "modifie": False,
                               "faces_retirees": 0}
    if source.suffix.lower() != ".glb" or not source.is_file():
        rapport["motif"] = "seul un fichier GLB existant est réparé"
        return rapport
    gltf, binaire = glb_lecture.lire(source)
    compression = [e for e in gltf.get("extensionsUsed", []) if e in COMPRESSIONS]
    if compression:
        rapport["motif"] = "géométrie compressée (%s) : indices non réécrits" % ", ".join(compression)
        return rapport
    a_retirer, brut, mesure = _faces_a_retirer(source)
    rapport.update(mesure)
    if not a_retirer.any():
        rapport.setdefault("motif", "aucun fragment flottant")
        return rapport
    if mesure["part_aire_flottante"] > PART_MAXIMALE_DE_DEBRIS:
        rapport["motif"] = ("les pièces séparées couvrent %.1f %% de la surface : ce ne sont pas des débris mais un "
                            "morceau du sujet, rien n'est retiré" % (100.0 * mesure["part_aire_flottante"]))
        return rapport
    # Les faces lues suivent l'ordre des primitives de `glb_lecture.primitives` (triangles seulement), comme
    # `juge_3d.maillage` : `piece` rend à chaque face le rang de sa primitive.
    primitives = glb_lecture.primitives(gltf)
    maillages_touches: dict[int, list[int]] = {}
    for rang in np.unique(brut.piece[a_retirer]):
        prim = primitives[int(rang)]
        brute = gltf["meshes"][prim["maillage"]]["primitives"][prim["primitive"]]
        de_la_primitive = brut.piece == rang
        garder = ~a_retirer[de_la_primitive]
        if "indices" in brute:
            acc = gltf["accessors"][brute["indices"]]
            indices = glb_lecture.accesseur(gltf, binaire, brute["indices"]).reshape(-1)
            type_np = glb_lecture.TYPES[acc["componentType"]]
        else:
            n = int(gltf["accessors"][brute["attributes"]["POSITION"]]["count"])
            indices, type_np, acc = np.arange(n), (np.uint16 if n <= 65535 else np.uint32), None
        triangles = indices[: len(indices) - len(indices) % 3].reshape(-1, 3)
        if len(triangles) != int(de_la_primitive.sum()):
            rapport["motif"] = "primitive %d : indices incohérents avec la lecture, fichier laissé intact" % rang
            return rapport
        restants = np.ascontiguousarray(triangles[garder].reshape(-1), dtype=type_np)
        rapport["faces_retirees"] += int((~garder).sum())
        if len(restants) == 0:
            maillages_touches.setdefault(prim["maillage"], []).append(prim["primitive"])
            continue
        vue_seule = acc is not None and "bufferView" in acc and "sparse" not in acc and sum(
            1 for a in gltf["accessors"] if a.get("bufferView") == acc["bufferView"]) == 1 and \
            not gltf["bufferViews"][acc["bufferView"]].get("byteStride")
        if vue_seule:
            # La liste raccourcie tient dans la place de l'ancienne : réécrite sur place, vue et compte réduits.
            vue = gltf["bufferViews"][acc["bufferView"]]
            debut = int(vue.get("byteOffset", 0)) + int(acc.get("byteOffset", 0))
            binaire[debut:debut + restants.nbytes] = restants.tobytes()
            vue["byteLength"] = int(acc.get("byteOffset", 0)) + restants.nbytes
            acc["count"] = int(len(restants))
        else:
            while len(binaire) % 4:
                binaire.append(0)
            debut = len(binaire)
            binaire += restants.tobytes()
            gltf["bufferViews"].append({"buffer": 0, "byteOffset": debut, "byteLength": restants.nbytes,
                                        "target": 34963})
            code = next(c for c, t in glb_lecture.TYPES.items() if t == type_np)
            gltf["accessors"].append({"bufferView": len(gltf["bufferViews"]) - 1, "componentType": code,
                                      "count": int(len(restants)), "type": "SCALAR"})
            brute["indices"] = len(gltf["accessors"]) - 1
    # Une primitive entièrement faite de débris disparaît ; un maillage ne peut pas rester sans primitive.
    for maillage, vides in maillages_touches.items():
        gltf["meshes"][maillage]["primitives"] = [p for i, p in enumerate(gltf["meshes"][maillage]["primitives"])
                                                 if i not in set(vides)]
    vides = [i for i, m in enumerate(gltf["meshes"]) if not m["primitives"]]
    if vides:
        nouveau = {}
        for ancien in range(len(gltf["meshes"])):
            if ancien not in vides:
                nouveau[ancien] = len(nouveau)
        gltf["meshes"] = [m for i, m in enumerate(gltf["meshes"]) if i not in vides]
        for noeud in gltf.get("nodes", []):
            if "mesh" in noeud:
                if noeud["mesh"] in nouveau:
                    noeud["mesh"] = nouveau[noeud["mesh"]]
                else:
                    del noeud["mesh"]
                    noeud.pop("skin", None)
                    noeud.pop("weights", None)
    # Écriture à côté puis remplacement : un arrêt en cours d'écriture ne laisse jamais un fichier tronqué.
    # (le provisoire garde l'extension .glb : la vérification le relit comme un GLB)
    descripteur, provisoire = tempfile.mkstemp(dir=str(cible.parent), prefix=cible.stem + ".", suffix=".provisoire.glb")
    os.close(descripteur)
    try:
        animation_gltf._ecrire(Path(provisoire), gltf, binaire)
        from juge_3d import solidite

        apres = solidite.mesurer(provisoire)
        restant = int((apres.get("morceaux") or {}).get("flottants", -1)) if apres.get("mesurable") else -1
        rapport["fragments_flottants_apres"] = restant
        if restant != 0:
            rapport["motif"] = "la réparation n'a pas ôté tous les fragments (%s restant) : fichier laissé intact" % restant
            rapport["faces_retirees"] = 0
            return rapport
        shutil.copymode(source, provisoire)                # le fichier réparé garde les droits de l'original
        os.replace(provisoire, cible)
    finally:
        if os.path.exists(provisoire):
            os.unlink(provisoire)
    rapport.update({"modifie": True, "sortie": str(cible)})
    return rapport


def _grappes(classe: dict[str, Any], morceau_point: np.ndarray, points: np.ndarray) -> list[np.ndarray]:
    """Pièces flottantes réunies quand elles se touchent entre elles (même contact que le juge)."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    from scipy.spatial import cKDTree

    libres = np.flatnonzero(classe["flottant"])
    if not len(libres):
        return []
    sel = np.isin(morceau_point, libres)
    paires = cKDTree(points[sel]).query_pairs(classe["contact"], output_type="ndarray")
    m = morceau_point[sel]
    rang = {int(x): i for i, x in enumerate(libres)}
    a = np.array([rang[int(x)] for x in m[paires[:, 0]]], dtype=np.int64) if len(paires) else np.zeros(0, np.int64)
    b = np.array([rang[int(x)] for x in m[paires[:, 1]]], dtype=np.int64) if len(paires) else np.zeros(0, np.int64)
    graphe = coo_matrix((np.ones(len(a), np.int8), (a, b)), shape=(len(libres), len(libres)))
    _, etiquette = connected_components(graphe, directed=False)
    return [libres[etiquette == e] for e in np.unique(etiquette)]


def rattacher(source: str | Path, sortie: str | Path | None = None) -> dict[str, Any]:
    """Translate chaque grappe de pièces flottantes proche du corps jusqu'au contact (voir l'en-tête). Écrit
    `sortie` (ou remplace `source`) seulement si une grappe a été rattachée et que la mesure du juge le confirme."""
    from scipy.spatial import cKDTree

    from juge_3d import maillage as lecture
    from juge_3d import solidite
    from monde import animation_gltf, glb_lecture

    source = Path(source)
    cible = Path(sortie) if sortie else source
    rapport: dict[str, Any] = {"schema": SCHEMA, "operation": "rattacher", "fichier": str(source), "sortie": None,
                               "modifie": False, "grappes": []}
    if source.suffix.lower() != ".glb" or not source.is_file():
        rapport["motif"] = "seul un fichier GLB existant est réparé"
        return rapport
    gltf, binaire = glb_lecture.lire(source)
    compression = [e for e in gltf.get("extensionsUsed", []) if e in COMPRESSIONS + ("KHR_mesh_quantization",)]
    if compression:
        rapport["motif"] = "géométrie compressée ou quantifiée (%s) : positions non réécrites" % ", ".join(compression)
        return rapport
    brut = lecture.lire(source)
    if not len(brut.faces):
        rapport["motif"] = "aucun triangle"
        return rapport
    soude = lecture.souder(brut)
    classe = _classer(soude)
    rapport.update({"fragments_flottants": int(classe["flottant"].sum()), "inclusions": int(classe["inclus"].sum())})
    if not classe["flottant"].any():
        rapport["motif"] = "aucun fragment flottant"
        return rapport
    aire_faces = lecture.aires(soude)
    par_face = np.maximum(1, np.ceil(aire_faces / max(classe["aire_totale"], 1e-300)
                                     * solidite.POINTS_DE_SURFACE)).astype(np.int64)
    face, points = solidite._points_sur_faces(soude.triangles, par_face)
    morceau_point = classe["morceau_face"][face]
    corps = ~(classe["flottant"] | classe["inclus"])
    attache_point = corps[morceau_point]
    diagonale = classe["diagonale"]
    deplacement_morceau = np.zeros((len(corps), 3))
    grappes = sorted(_grappes(classe, morceau_point, points),
                     key=lambda g: -float(classe["aire"][g].sum()))
    restantes = list(grappes)
    while restantes:
        arbre = cKDTree(points[attache_point])
        candidats = []
        for g in restantes:
            dans = np.flatnonzero(np.isin(morceau_point, g))
            distance, plus_proche = arbre.query(points[dans], k=1)
            i = int(np.argmin(distance))
            etendue = float(np.linalg.norm(np.ptp(points[dans], axis=0)))
            candidats.append((float(distance[i]), g, dans, int(dans[i]),
                              int(np.flatnonzero(attache_point)[plus_proche[i]]), etendue))
        candidats.sort(key=lambda c: c[0])
        ecart, g, dans, p, q, etendue = candidats[0]
        entree = {"morceaux": [int(x) for x in g], "faces": int(np.isin(classe["morceau_face"], g).sum()),
                  "part_aire": round(float(classe["aire"][g].sum() / classe["aire_totale"]), 6),
                  "ecart_relatif": round(ecart / diagonale, 6), "etendue_relative": round(etendue / diagonale, 6)}
        if ecart > ECART_MAXIMAL_DE_RATTACHEMENT * diagonale or ecart > PART_DE_SA_TAILLE * etendue:
            entree["rattachee"] = False
            entree["motif"] = "écart trop grand devant l'objet ou devant la pièce : débris ou autre objet"
            rapport["grappes"].append(entree)
            restantes = [c[1] for c in candidats[1:]]
            continue
        delta = points[q] - points[p]
        deplacement_morceau[g] = delta
        points[dans] += delta
        attache_point[dans] = True
        entree.update({"rattachee": True, "deplacement": [round(float(v), 9) for v in delta]})
        rapport["grappes"].append(entree)
        restantes = [c[1] for c in candidats[1:]]
    deplaces = np.flatnonzero(np.any(deplacement_morceau != 0, axis=1))
    if not len(deplaces):
        rapport["motif"] = "aucune grappe assez proche du corps pour être rattachée"
        return rapport
    # Sommets lus → déplacement monde → déplacement dans le repère de l'accesseur de chaque primitive.
    sommet_soude = soude.soudure
    morceau_sommet_soude = np.full(len(soude.sommets), -1, np.int64)
    morceau_sommet_soude[soude.faces.reshape(-1)] = np.repeat(classe["morceau_face"], 3)
    delta_lu = np.zeros((len(brut.sommets), 3))
    m_lu = morceau_sommet_soude[sommet_soude]
    bouge_lu = m_lu >= 0
    bouge_lu[bouge_lu] = np.isin(m_lu[bouge_lu], deplaces)
    delta_lu[bouge_lu] = deplacement_morceau[m_lu[bouge_lu]]
    primitives = glb_lecture.primitives(gltf)
    a_ecrire: dict[int, dict[int, np.ndarray]] = {}
    decalage = 0
    for prim in primitives:
        brute = gltf["meshes"][prim["maillage"]]["primitives"][prim["primitive"]]
        if "POSITION" not in prim["attributs"] or int(brute.get("mode", 4)) != 4:
            continue
        i_acc = prim["attributs"]["POSITION"]
        n = int(gltf["accessors"][i_acc]["count"])
        tranche = slice(decalage, decalage + n)
        decalage += n
        lignes = np.flatnonzero(bouge_lu[tranche])
        if not len(lignes):
            continue
        local = delta_lu[tranche][lignes] @ np.linalg.inv(prim["matrice"][:3, :3]).T
        deja = a_ecrire.setdefault(i_acc, {})
        for ligne, d in zip(lignes, local):
            if int(ligne) in deja and not np.allclose(deja[int(ligne)], d, atol=1e-9 * diagonale):
                rapport["motif"] = ("un même sommet est dessiné par deux nœuds qui demanderaient deux déplacements : "
                                    "fichier laissé intact")
                return rapport
            deja[int(ligne)] = d
    for i_acc, lignes in a_ecrire.items():
        acc = gltf["accessors"][i_acc]
        if acc.get("componentType") != 5126 or acc.get("sparse") or "bufferView" not in acc:
            rapport["motif"] = "positions de l'accesseur %d non flottantes ou creuses : fichier laissé intact" % i_acc
            return rapport
        vue = gltf["bufferViews"][acc["bufferView"]]
        debut = int(vue.get("byteOffset", 0)) + int(acc.get("byteOffset", 0))
        pas = int(vue.get("byteStride") or 12)
        valeurs = glb_lecture.accesseur(gltf, binaire, i_acc)
        for ligne, d in lignes.items():
            valeurs[ligne] += d
            binaire[debut + ligne * pas: debut + ligne * pas + 12] = np.asarray(valeurs[ligne], np.float32).tobytes()
        v32 = valeurs.astype(np.float32)
        acc["min"] = [float(x) for x in v32.min(axis=0)]
        acc["max"] = [float(x) for x in v32.max(axis=0)]
    descripteur, provisoire = tempfile.mkstemp(dir=str(cible.parent), prefix=cible.stem + ".", suffix=".provisoire.glb")
    os.close(descripteur)
    try:
        animation_gltf._ecrire(Path(provisoire), gltf, binaire)
        apres = solidite.mesurer(provisoire)
        m = apres.get("morceaux") or {}
        rattachees = sum(1 for g in rapport["grappes"] if g.get("rattachee"))
        rapport.update({"grappes_rattachees": rattachees, "fragments_flottants_apres": int(m.get("flottants", -1)),
                        "inclusions_apres": int(m.get("inclus", -1))})
        if not apres.get("mesurable") or m.get("flottants", 0) >= rapport["fragments_flottants"] \
                or m.get("inclus") != rapport["inclusions"]:
            rapport["motif"] = "la mesure du juge ne confirme pas le rattachement : fichier laissé intact"
            return rapport
        shutil.copymode(source, provisoire)                # mkstemp crée en 0600 : droits de l'original gardés
        os.replace(provisoire, cible)
    finally:
        if os.path.exists(provisoire):
            os.unlink(provisoire)
    rapport.update({"modifie": True, "sortie": str(cible)})
    return rapport


def main(arguments: list[str] | None = None) -> int:
    a = argparse.ArgumentParser(description="Retirer d'un GLB les fragments qui flottent à côté du sujet")
    a.add_argument("fichier")
    a.add_argument("--sortie", help="fichier réparé (par défaut : remplace l'entrée)")
    a.add_argument("--rattacher", action="store_true", help="rattacher au corps les pièces proches au lieu de retirer")
    args = a.parse_args(arguments)
    rapport = rattacher(args.fichier, args.sortie) if args.rattacher else retirer(args.fichier, args.sortie)
    print(json.dumps(rapport, ensure_ascii=False, indent=1))
    return 0 if rapport.get("modifie") or rapport.get("fragments_flottants", 0) == 0 else 2


if __name__ == "__main__":
    raise SystemExit(main())
