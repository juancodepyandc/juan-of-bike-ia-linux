"""Raffinage de forme par UltraShape-1.0, derrière TRELLIS.2 : adaptateur du pipeline.

UltraShape-1.0 (Jia et al. 2025, arXiv:2512.21185) reprend un maillage grossier et l'image de référence détourée,
encode la surface en jetons localisés par voxels et régénère la géométrie fine par diffusion (DiT à mélange
d'experts), puis extrait la surface à une grille de 1024³. Le moteur tourne dans un environnement à part
(`~/.local/share/auroraia/envs/ultrashape`) par `ultrashape_moteur.py` ; ce module ne charge ni torch ni le
modèle : il prépare la commande, la lance, relit le rapport du moteur et rend un CANDIDAT.

Il ne remplace jamais un livrable : l'adoption d'un candidat appartient au juge mesuré (`juge_3d`), sur les mêmes
exigences que le maillage d'origine. Toute impossibilité (code, environnement, poids, image sans silhouette, délai,
moteur en échec) est rendue avec son motif, jamais tue.

Licence : le dépôt porte la TENCENT HUNYUAN 3D 2.1 COMMUNITY LICENSE (territoire hors UE) ; usage strictement
personnel, décision de Juan du 28/11/2026 (`audit/3d_2026-11-28/modeles_candidats.json`).
"""
from __future__ import annotations

import json
import os
import subprocess
import time
from pathlib import Path
from typing import Any, Callable

SCHEMA = "aurora.raffinage-ultrashape.v1"
BASE = Path.home() / ".local" / "share" / "auroraia"
RACINE = Path(os.environ.get("AURORA_ULTRASHAPE_ROOT", str(BASE / "external" / "UltraShape-1.0"))).expanduser()
PYTHON = Path(os.environ.get("AURORA_ULTRASHAPE_PYTHON", str(BASE / "envs" / "ultrashape" / "bin" / "python"))
              ).expanduser()
MOTEUR = Path(__file__).resolve().parent / "ultrashape_moteur.py"
DEPOT_POIDS = "infinith/UltraShape"
FICHIER_POIDS = "ultrashape_v1.pt"
DELAI_S = 3000.0      # mesuré le 05/12/2026 sur la RTX 5070 Ti : voir application/output/3d/juge/ultrashape/


def point_de_controle() -> Path | None:
    """Poids locaux seulement (aucun téléchargement) : variable d'environnement, puis cache du Hub."""
    env = os.environ.get("AURORA_ULTRASHAPE_CHECKPOINT", "").strip()
    if env:
        return Path(env).expanduser() if Path(env).expanduser().is_file() else None
    cache = Path(os.environ.get("HF_HUB_CACHE", str(Path.home() / ".cache" / "huggingface" / "hub")))
    instantanes = sorted((cache / ("models--" + DEPOT_POIDS.replace("/", "--")) / "snapshots").glob(
        "*/" + FICHIER_POIDS))
    return instantanes[-1] if instantanes else None


def disponibilite() -> dict[str, Any]:
    """Ce qui manque pour lancer le moteur (vide : tout est là)."""
    manques = []
    if not (RACINE / "ultrashape").is_dir():
        manques.append("code UltraShape-1.0 absent (%s)" % RACINE)
    if not (RACINE / "configs" / "infer_dit_refine.yaml").is_file():
        manques.append("configuration infer_dit_refine.yaml absente")
    if not PYTHON.is_file():
        manques.append("environnement à part absent (%s)" % PYTHON)
    if point_de_controle() is None:
        manques.append("poids %s/%s absents du cache local" % (DEPOT_POIDS, FICHIER_POIDS))
    return {"pret": not manques, "manques": manques}


def _image_detouree(image: Path) -> bool:
    from PIL import Image

    with Image.open(image) as im:
        return im.mode == "RGBA" and im.getchannel("A").getextrema()[0] < 255


def raffiner(maillage: str | Path, image: str | Path, dossier: str | Path, *, pas: int = 50,
             latents: int = 32768, octree: int = 1024, graine: int = 42, delai_s: float = DELAI_S,
             lanceur: Callable[..., subprocess.CompletedProcess] | None = None) -> dict[str, Any]:
    """Lance le moteur sur (`maillage`, `image`) ; écrit `dossier/raffine.glb`, `moteur.json` et `moteur.log`.

    Rend {"ok", "candidat", "moteur", "motif", "duree_s"}. `lanceur` remplace `subprocess.run` (tests)."""
    debut = time.monotonic()
    maillage, image, dossier = Path(maillage), Path(image), Path(dossier)
    rapport: dict[str, Any] = {"schema": SCHEMA, "ok": False, "candidat": None,
                               "entree": {"maillage": str(maillage), "image": str(image)}}
    etat = disponibilite()
    if not etat["pret"]:
        rapport["motif"] = "UltraShape indisponible : " + " ; ".join(etat["manques"])
        return rapport
    if not maillage.is_file() or not image.is_file():
        rapport["motif"] = "maillage ou image introuvable"
        return rapport
    if not _image_detouree(image):
        rapport["motif"] = "image sans silhouette (canal alpha) : UltraShape exige une référence détourée"
        return rapport
    dossier.mkdir(parents=True, exist_ok=True)
    candidat, json_moteur = dossier / "raffine.glb", dossier / "moteur.json"
    for ancien in (candidat, json_moteur):
        ancien.unlink(missing_ok=True)
    commande = [str(PYTHON), "-u", str(MOTEUR), "--racine", str(RACINE),
                "--config", str(RACINE / "configs" / "infer_dit_refine.yaml"), "--ckpt", str(point_de_controle()),
                "--image", str(image.resolve()), "--mesh", str(maillage.resolve()), "--sortie", str(candidat),
                "--rapport", str(json_moteur), "--steps", str(pas), "--num-latents", str(latents),
                "--octree-res", str(octree), "--seed", str(graine)]
    env = {**os.environ, "HF_HUB_OFFLINE": "1", "PYTHONNOUSERSITE": "1"}
    lancer = lanceur or subprocess.run
    with (dossier / "moteur.log").open("w", encoding="utf-8") as journal:
        try:
            fin = lancer(commande, cwd=str(RACINE), env=env, stdout=journal, stderr=subprocess.STDOUT,
                         timeout=delai_s, check=False)
        except subprocess.TimeoutExpired:
            rapport.update({"motif": "UltraShape hors délai (%.0f s)" % delai_s,
                            "duree_s": round(time.monotonic() - debut, 1)})
            return rapport
    moteur = json.loads(json_moteur.read_text(encoding="utf-8")) if json_moteur.is_file() else None
    rapport["moteur"] = moteur
    rapport["duree_s"] = round(time.monotonic() - debut, 1)
    if fin.returncode != 0 or not (moteur or {}).get("ok") or not candidat.is_file() or candidat.stat().st_size == 0:
        rapport["motif"] = "moteur en échec (code %s) : %s" % (fin.returncode, (moteur or {}).get(
            "motif", "aucun rapport du moteur"))
        return rapport
    rapport.update({"ok": True, "candidat": str(candidat)})
    return rapport


def materiau_sans_texture(chemin: str | Path):
    """Le matériau du maillage remplacé, pour que le raffiné se présente au juge comme lui : un raffineur rend une
    géométrie nue, que l'instrument de fidélité refuse à juste titre de mesurer (couleur de base inconnue, mesuré
    le 05/12/2026 sur le personnage). Seuls les facteurs se transportent (le raffiné n'a pas de coordonnées UV) :
    un matériau texturé rend `None`, et le refus du juge reste alors la réponse honnête."""
    import pygltflib
    import trimesh

    g = pygltflib.GLTF2().load(str(chemin))
    if not g.materials:
        return None
    m = g.materials[0]
    pbr = m.pbrMetallicRoughness
    if pbr is None or pbr.baseColorTexture is not None or pbr.metallicRoughnessTexture is not None:
        return None
    return trimesh.visual.material.PBRMaterial(
        name=m.name, baseColorFactor=pbr.baseColorFactor, metallicFactor=pbr.metallicFactor,
        roughnessFactor=pbr.roughnessFactor, emissiveFactor=m.emissiveFactor, alphaMode=m.alphaMode,
        doubleSided=m.doubleSided)


def _avec_materiau(maillage, materiau):
    import trimesh

    if materiau is not None:
        maillage.visual = trimesh.visual.TextureVisuals(material=materiau)
    return maillage


_TYPES_GLTF = {5120: "int8", 5121: "uint8", 5122: "int16", 5123: "uint16", 5125: "uint32", 5126: "float32"}
_COMPOSANTES = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4}


def lire_sommets_faces(chemin: str | Path):
    """Sommets (float64) et faces (int64) de toutes les primitives triangulées d'un GLB, en coordonnées monde de
    la scène, lus directement dans le tampon binaire : le chargeur de trimesh fait plusieurs copies intermédiaires
    (un raffiné de 28 M de faces dépassait 10 Go avant même la décimation, 05/12/2026)."""
    import numpy as np
    import pygltflib
    import trimesh

    g = pygltflib.GLTF2().load(str(chemin))
    blob = g.binary_blob()

    def accesseur(i):
        a = g.accessors[i]
        vue = g.bufferViews[a.bufferView]
        n = _COMPOSANTES[a.type]
        dt = np.dtype(_TYPES_GLTF[a.componentType])
        debut = (vue.byteOffset or 0) + (a.byteOffset or 0)
        pas = vue.byteStride or n * dt.itemsize
        if pas == n * dt.itemsize:
            return np.frombuffer(blob, dtype=dt, count=a.count * n, offset=debut).reshape(a.count, n)
        brut = np.frombuffer(blob, dtype=np.uint8, count=pas * (a.count - 1) + n * dt.itemsize, offset=debut)
        return np.lib.stride_tricks.as_strided(brut, (a.count, n * dt.itemsize), (pas, 1)).copy().view(dt)

    def matrice(noeud):
        if noeud.matrix:
            return np.asarray(noeud.matrix, dtype=np.float64).reshape(4, 4).T
        t = trimesh.transformations
        m = np.eye(4)
        if noeud.scale:
            m = np.diag(list(noeud.scale) + [1.0]) @ m
        if noeud.rotation:
            x, y, z, w = noeud.rotation
            m = t.quaternion_matrix([w, x, y, z]) @ m
        if noeud.translation:
            m = t.translation_matrix(noeud.translation) @ m
        return m

    sommets, faces, decalage = [], [], 0

    def parcourir(i, parent):
        noeud = g.nodes[i]
        monde = parent @ matrice(noeud)
        nonlocal decalage
        if noeud.mesh is not None:
            for prim in g.meshes[noeud.mesh].primitives:
                if prim.mode not in (None, 4):
                    continue
                v = accesseur(prim.attributes.POSITION).astype(np.float64)
                f = (accesseur(prim.indices).reshape(-1, 3).astype(np.int64) if prim.indices is not None
                     else np.arange(len(v), dtype=np.int64).reshape(-1, 3))
                if not np.allclose(monde, np.eye(4)):
                    v = v @ monde[:3, :3].T + monde[:3, 3]
                sommets.append(v)
                faces.append(f + decalage)
                decalage += len(v)
        for enfant in noeud.children or []:
            parcourir(enfant, monde)

    scene = g.scenes[g.scene or 0]
    for i in scene.nodes:
        parcourir(i, np.eye(4))
    del blob, g
    if len(sommets) == 1:
        return sommets[0], faces[0]
    return np.concatenate(sommets), np.concatenate(faces)


def _cellules(v, pas, origine):
    import numpy as np

    c = np.floor((v - origine) / pas).astype(np.int64)
    dims = c.max(axis=0) + 1
    return (c[:, 0] * dims[1] + c[:, 1]) * dims[2] + c[:, 2]


def regrouper_par_quadriques(v, f, sommets_vises: int, *, bloc: int = 4_000_000, iterations: int = 3):
    """Regroupement de sommets par grille guidé par les quadriques (Lindstrom, « Out-of-core simplification of
    large polygonal models », SIGGRAPH 2000) : chaque cellule de la grille devient un sommet, placé au point qui
    minimise la somme des quadriques (plans pondérés par l'aire) des faces qui la touchent — sur un pli, il tombe
    sur l'arête, pas au centre de la cellule. Mémoire linéaire et faible (faces traitées par blocs), là où une
    décimation par contraction d'arêtes tient des structures de plusieurs dizaines d'octets par face (28 M de faces
    dépassaient 10 Go, 05/12/2026). Le pas de grille est ajusté pour ~`sommets_vises` cellules occupées.

    La résolution n'est perdue qu'en dessous de la cellule : utilisé comme première passe vers un multiple du
    budget final, la passe quadrique finale fixe la surface livrée."""
    import numpy as np

    v = np.asarray(v, dtype=np.float64)
    f = np.asarray(f, dtype=np.int64)
    origine = v.min(axis=0) - 1e-9
    aire = 0.0
    for d in range(0, len(f), bloc):
        t = v[f[d:d + bloc]]
        aire += 0.5 * np.linalg.norm(np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]), axis=1).sum()
    pas = float(np.sqrt(aire / max(sommets_vises, 1)))
    for _ in range(iterations):
        occupees = len(np.unique(_cellules(v, pas, origine)))
        pas *= float(np.sqrt(occupees / sommets_vises))
    cle = _cellules(v, pas, origine)
    cles, sommet_vers_cellule = np.unique(cle, return_inverse=True)
    del cle
    n = len(cles)
    # Quadrique par cellule : A (3×3 symétrique, 6 termes), b (3), et moyenne des sommets en repli.
    Q = np.zeros((n, 9))
    for d in range(0, len(f), bloc):
        fb = f[d:d + bloc]
        t = v[fb]
        nrm = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
        aires = np.linalg.norm(nrm, axis=1)
        ok = aires > 0
        u = np.zeros_like(nrm)
        u[ok] = nrm[ok] / aires[ok, None]
        dd = -(u * t[:, 0]).sum(axis=1)
        w = 0.5 * aires
        termes = np.stack([u[:, 0] * u[:, 0], u[:, 0] * u[:, 1], u[:, 0] * u[:, 2], u[:, 1] * u[:, 1],
                           u[:, 1] * u[:, 2], u[:, 2] * u[:, 2], u[:, 0] * dd, u[:, 1] * dd, u[:, 2] * dd], axis=1)
        termes *= w[:, None]
        for k in range(3):
            idx = sommet_vers_cellule[fb[:, k]]
            for j in range(9):
                Q[:, j] += np.bincount(idx, weights=termes[:, j], minlength=n)
        del t, nrm, termes
    moyenne = np.stack([np.bincount(sommet_vers_cellule, weights=v[:, j], minlength=n) for j in range(3)], axis=1)
    moyenne /= np.bincount(sommet_vers_cellule, minlength=n)[:, None]
    A = np.empty((n, 3, 3))
    A[:, 0, 0], A[:, 0, 1], A[:, 0, 2] = Q[:, 0], Q[:, 1], Q[:, 2]
    A[:, 1, 0], A[:, 1, 1], A[:, 1, 2] = Q[:, 1], Q[:, 3], Q[:, 4]
    A[:, 2, 0], A[:, 2, 1], A[:, 2, 2] = Q[:, 2], Q[:, 4], Q[:, 5]
    b = Q[:, 6:9]
    del Q
    # x = moyenne + pseudo-inverse tronquée de A appliquée au résidu : les directions mal déterminées (plan, arête)
    # gardent la moyenne, et le point ne sort pas de sa cellule.
    val, vec = np.linalg.eigh(A)
    seuil = 1e-3 * np.maximum(val[:, 2:3], 1e-30)
    inv = np.where(val > seuil, 1.0 / np.where(val > seuil, val, 1.0), 0.0)
    residu = -(b + np.einsum("nij,nj->ni", A, moyenne))
    coeffs = np.einsum("nji,nj->ni", vec, residu) * inv
    x = moyenne + np.einsum("nij,nj->ni", vec, coeffs)
    bas = origine + np.floor((moyenne - origine) / pas) * pas
    x = np.minimum(np.maximum(x, bas), bas + pas)
    del A, val, vec
    nf = sommet_vers_cellule[f]
    nf = nf[(nf[:, 0] != nf[:, 1]) & (nf[:, 1] != nf[:, 2]) & (nf[:, 0] != nf[:, 2])]
    # Une même face peut naître de plusieurs faces fines : elle n'est gardée qu'une fois par orientation.
    rot = np.argmin(nf, axis=1)
    nf = np.stack([nf[np.arange(len(nf)), rot], nf[np.arange(len(nf)), (rot + 1) % 3],
                   nf[np.arange(len(nf)), (rot + 2) % 3]], axis=1)
    nf = np.unique(nf, axis=0)
    utilises, nf = np.unique(nf, return_inverse=True)
    return x[utilises], nf.reshape(-1, 3), float(pas)


def ramener_au_budget(source: str | Path, faces_cible: int, sortie: str | Path, *, materiau=None,
                      facteur_premiere_passe: int = 10) -> dict[str, Any]:
    """Le maillage raffiné décimé au nombre de faces du maillage qu'il remplace : un raffineur rend des millions de
    faces (13,7 M sur le fauteuil, 28 M avec Direct3D-V3, 05/12/2026) que la livraison ramène de toute façon au
    budget de l'export. La comparaison avant → après se fait donc à budget égal, par la même décimation quadrique que
    le nettoyage du pipeline (`mesh_sanitize._soft_clean` : normales et bords préservés), sans rien retirer d'autre.

    Au-delà de `facteur_premiere_passe` fois le budget, une première passe à mémoire linéaire
    (`regrouper_par_quadriques`) ramène d'abord à ce multiple : MeshLab comme fast_simplification tiennent des
    structures de plusieurs dizaines d'octets par face, et 28 M de faces dépassaient le plafond de 10 Go (mesuré le
    05/12/2026 : lecture 2,3 Go, fast_simplification au-delà de 10 Go). La passe finale, celle qui fixe la surface livrée, reste celle de MeshLab."""
    import gc

    import numpy as np
    import pymeshlab
    import trimesh

    v, f = lire_sommets_faces(source)
    avant = int(len(f))
    if avant <= faces_cible:
        _avec_materiau(trimesh.Trimesh(v, f, process=False), materiau).export(str(sortie))
        return {"ok": True, "faces_avant": avant, "faces_apres": avant, "decime": False}
    passes = []
    if avant > facteur_premiere_passe * faces_cible:
        intermediaire = facteur_premiere_passe * faces_cible
        v, f, pas = regrouper_par_quadriques(v, f, intermediaire // 2)
        passes.append({"methode": "regroupement par quadriques (Lindstrom 2000)", "faces": int(len(f)),
                       "pas_de_grille": pas})
        gc.collect()
    ms = pymeshlab.MeshSet()
    ms.add_mesh(pymeshlab.Mesh(vertex_matrix=np.asarray(v, dtype=np.float64), face_matrix=np.asarray(f, dtype=np.int32)))
    del v, f
    gc.collect()
    ms.meshing_decimation_quadric_edge_collapse(targetfacenum=int(faces_cible), preservenormal=True,
                                                planarquadric=True, preserveboundary=True, boundaryweight=2.0,
                                                qualitythr=0.3)
    c = ms.current_mesh()
    r = trimesh.Trimesh(c.vertex_matrix(), c.face_matrix(), process=False)
    passes.append({"methode": "pymeshlab quadric_edge_collapse", "faces": int(len(r.faces))})
    _avec_materiau(r, materiau).export(str(sortie))
    return {"ok": True, "faces_avant": avant, "faces_apres": int(len(r.faces)), "decime": True, "passes": passes}


def _controles(verdict_fichier: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Tous les contrôles d'un verdict de fichier, par clé (la même clé peut servir plusieurs exigences)."""
    sortie: dict[str, dict[str, Any]] = {}
    for bloc in verdict_fichier.get("exigences", {}).values():
        for c in bloc.get("controles", []):
            sortie.setdefault(c["cle"], c)
    return sortie


# Mesures de la fidélité qui jugent l'albédo (le juge le dit lui-même : sur un modèle sans texture ni couleur de
# sommet, elles comparent un aplat déclaré à une photo). Une géométrie sans texture ne s'y départage pas : le
# pipeline cuit la texture APRÈS le raffinage.
CLES_D_ALBEDO = ("fidelite.couleur", "fidelite.structure")


def geometrie_sans_albedo(chemin: str | Path) -> bool:
    """Vrai si aucune primitive ne porte de texture ni de couleur de sommet : la couleur vue est l'aplat déclaré."""
    import pygltflib

    g = pygltflib.GLTF2().load(str(chemin))
    for m in g.meshes:
        for p in m.primitives:
            if p.attributes.COLOR_0 is not None:
                return False
    for mat in g.materials or []:
        pbr = mat.pbrMetallicRoughness
        if (pbr is not None and pbr.baseColorTexture is not None) or mat.emissiveTexture is not None:
            return False
    return True


def comparer(avant: dict[str, Any], apres: dict[str, Any], *, instruments_decisifs: tuple[str, ...] = ("verite",),
             cles_non_decisives: tuple[str, ...] = ()) -> dict[str, Any]:
    """Décision d'adoption d'un candidat d'après les verdicts du juge sur l'original et sur le candidat.

    Adopté seulement si (1) aucune exigence tenue par l'original n'est perdue, (2) aucun contrôle tenu ne devient
    non tenu, (3) aucune mesure des instruments décisifs ne recule et au moins une progresse strictement.
    Une mesure décisive absente d'un côté interdit l'adoption : on n'adopte pas sur ce qu'on n'a pas mesuré.
    `cles_non_decisives` (les mesures d'albédo entre deux géométries sans texture) restent rapportées et soumises à
    la règle (2), mais ne décident pas en (3)."""
    ca, cp = _controles(avant), _controles(apres)
    lignes, raisons = [], []
    progres = False
    for cle in sorted(set(ca) | set(cp)):
        a, p = ca.get(cle, {}), cp.get(cle, {})
        ma, mp, sens = a.get("mesure"), p.get("mesure"), a.get("sens") or p.get("sens")
        evolution = None
        if isinstance(ma, (int, float)) and isinstance(mp, (int, float)) and sens in ("min", "max"):
            evolution = "progres" if (mp > ma if sens == "min" else mp < ma) else (
                "egal" if mp == ma else "recul")
        lignes.append({"cle": cle, "sens": sens, "avant": ma, "apres": mp, "statut_avant": a.get("statut"),
                       "statut_apres": p.get("statut"), "evolution": evolution})
        if a.get("statut") == "tenu" and p.get("statut") != "tenu":
            raisons.append("%s : tenu avant, %s après" % (cle, p.get("statut", "absent")))
        if (a.get("instrument") or p.get("instrument")) in instruments_decisifs and cle not in cles_non_decisives:
            if evolution is None:
                raisons.append("%s : mesure décisive absente ou non comparable" % cle)
            elif evolution == "recul":
                raisons.append("%s : recule (%s → %s)" % (cle, ma, mp))
            elif evolution == "progres":
                progres = True
    ea = {e: b["statut"] for e, b in avant.get("exigences", {}).items()}
    ep = {e: b["statut"] for e, b in apres.get("exigences", {}).items()}
    for e, s in ea.items():
        if s == "tenue" and ep.get(e) != "tenue":
            raisons.append("exigence %s : tenue avant, %s après" % (e, ep.get(e, "absente")))
    if not progres:
        raisons.append("aucune mesure décisive ne progresse")
    return {"adopte": not raisons, "raisons": raisons, "controles": lignes,
            "exigences": {"avant": ea, "apres": ep}, "verdicts": {"avant": avant.get("verdict"),
                                                                   "apres": apres.get("verdict")}}


def instruments_decisifs(contexte: dict[str, Any]) -> tuple[str, ...]:
    """La mesure qui décide : la vérité terrain quand la demande la fournit, sinon la fidélité à la référence."""
    return ("verite",) if contexte.get("verite") else ("fidelite",)


def epreuve(original: str | Path, candidat: str | Path, exigences: list[str], contexte: dict[str, Any],
            dossier: str | Path, decisifs: tuple[str, ...] | None = None) -> dict[str, Any]:
    """Juge l'original et le candidat sur les mêmes exigences, le même contexte et le même état des seuils (lu une
    fois, jamais écrit : le cliquet n'apprend que des livraisons acceptées), écrit `epreuve.json` et rend la
    décision de `comparer`."""
    from juge_3d import seuils, verdict

    etat = seuils.lire()
    avant = verdict.juger(original, list(exigences), contexte=dict(contexte), etat_seuils=etat)
    apres = verdict.juger(candidat, list(exigences), contexte=dict(contexte), etat_seuils=etat)
    decisifs = decisifs or instruments_decisifs(contexte)
    hors = CLES_D_ALBEDO if geometrie_sans_albedo(original) and geometrie_sans_albedo(candidat) else ()
    decision = comparer(avant, apres, instruments_decisifs=decisifs, cles_non_decisives=hors)
    rapport = {"schema": "aurora.epreuve-ultrashape.v1", "original": str(original), "candidat": str(candidat),
               "exigences": list(exigences), "contexte": contexte, "instruments_decisifs": list(decisifs),
               "cles_non_decisives": list(hors), **decision,
               "verdict_complet": {"avant": avant, "apres": apres}}
    dossier = Path(dossier)
    dossier.mkdir(parents=True, exist_ok=True)
    (dossier / "epreuve.json").write_text(json.dumps(rapport, ensure_ascii=False, indent=1, default=str),
                                         encoding="utf-8")
    return rapport
