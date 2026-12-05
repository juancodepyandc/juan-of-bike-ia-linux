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


from glb_monde import lire_sommets_faces  # noqa: E402,F401 - lecture directe (voir glb_monde)


def _decimer_meshlab(v, f, cible: int, *, gele=None):
    """Une passe quadrique de MeshLab, topologie préservée ; avec `gele` (booléen par sommet), seules les faces
    dont aucun sommet n'est gelé sont simplifiées et les sommets gelés gardent exactement leur position."""
    import numpy as np
    import pymeshlab

    ms = pymeshlab.MeshSet()
    if gele is None:
        ms.add_mesh(pymeshlab.Mesh(np.asarray(v, dtype=np.float64), np.asarray(f, dtype=np.int32)))
    else:
        ms.add_mesh(pymeshlab.Mesh(np.asarray(v, dtype=np.float64), np.asarray(f, dtype=np.int32),
                                   v_scalar_array=np.asarray(gele, dtype=np.float64)))
        ms.compute_selection_by_condition_per_face(condselect="(q0 == 0) && (q1 == 0) && (q2 == 0)")
    ms.meshing_decimation_quadric_edge_collapse(targetfacenum=int(cible), preservenormal=True, planarquadric=True,
                                                preserveboundary=True, boundaryweight=2.0, qualitythr=0.3,
                                                preservetopology=True, selected=gele is not None)
    return ms


def decimer_par_tranches(v, f, faces_visees: int, *, faces_par_tranche: int = 5_000_000):
    """Décimation hors mémoire, sans souder ce qui ne l'est pas : le maillage est coupé en tranches le long de son
    plus grand axe (chaque face va à la tranche de son centroïde), chaque tranche est simplifiée par MeshLab en
    gelant les sommets qu'elle partage avec une autre (ils gardent exactement leur position), puis les tranches
    sont recousues sur ces sommets, par égalité exacte de coordonnées. Les bandes de coupe restent à pleine
    résolution ; la passe finale de l'appelant les simplifie avec le reste.

    Un regroupement par grille (Lindstrom 2000) avait été essayé d'abord : sur le fauteuil de Direct3D-V3 (28 M de
    faces, nappes doubles très proches), il collait les nappes qu'une cellule enjambe (857 197 arêtes non variétés
    sur 3,8 M de faces, 05/12/2026) et la décimation à topologie préservée s'arrêtait à 1,5 M de faces."""
    import gc

    import numpy as np

    v = np.asarray(v, dtype=np.float64)
    f = np.asarray(f, dtype=np.int64)
    n_tranches = int(np.ceil(len(f) / float(faces_par_tranche)))
    axe = int(np.argmax(np.ptp(v, axis=0)))
    centre = v[f, axe].mean(axis=1)
    bornes = np.quantile(centre, np.linspace(0, 1, n_tranches + 1)[1:-1]) if n_tranches > 1 else np.array([])
    tranche = np.searchsorted(bornes, centre, side="right")
    del centre
    # Un sommet touché par des faces de deux tranches est gelé.
    premiere = np.full(len(v), -1, dtype=np.int64)
    gele = np.zeros(len(v), dtype=bool)
    for k in range(3):
        idx = f[:, k]
        vu = premiere[idx]
        gele[idx[(vu >= 0) & (vu != tranche)]] = True
        premiere[idx[vu < 0]] = tranche[vu < 0]
        # Plusieurs faces d'un même sommet dans le même passage : la première écrite gagne, les autres se relisent.
        vu = premiere[idx]
        gele[idx[vu != tranche]] = True
    del premiere
    sommets, faces, decalage = [], [], 0
    for t in range(n_tranches):
        ft = f[tranche == t]
        utilises, locales = np.unique(ft, return_inverse=True)
        cible = max(4, int(round(faces_visees * len(ft) / len(f))))
        ms = _decimer_meshlab(v[utilises], locales.reshape(-1, 3), cible, gele=gele[utilises])
        c = ms.current_mesh()
        sommets.append(c.vertex_matrix())
        faces.append(c.face_matrix().astype(np.int64) + decalage)
        decalage += len(sommets[-1])
        del ms, c, ft, utilises, locales
        gc.collect()
    v2 = np.concatenate(sommets)
    f2 = np.concatenate(faces)
    del sommets, faces
    uniques, inverse = np.unique(v2, axis=0, return_inverse=True)
    f2 = inverse.reshape(-1)[f2]
    return uniques, f2


# MeshLab tient ~0,55 Ko par face en décimant (mesuré le 05/12/2026 : 5,7 M de faces → 3,3 Go) : au-delà, la
# décimation ne tient plus sous le plafond de 10 Go et une première passe à mémoire linéaire s'impose.
FACES_MAX_MESHLAB = 12_000_000


def _paires_autour_des_aretes(v, f, inverse, compte):
    """Demi-arêtes appariées autour des arêtes non variétés (voir `separer_pincements`)."""
    import numpy as np

    idx = np.nonzero(compte[inverse] > 2)[0]
    if not len(idx):
        return np.zeros(0, dtype=np.int64), np.zeros(0, dtype=np.int64)
    ordre = idx[np.argsort(inverse[idx], kind="stable")]
    groupes = np.split(ordre, np.nonzero(np.diff(inverse[ordre]))[0] + 1)
    p1, p2 = [], []
    for demi in groupes:
        face, k = demi // 3, demi % 3
        a = v[f[face[0], k[0]]]
        b = v[f[face[0], (k[0] + 1) % 3]]
        d = (b - a) / max(np.linalg.norm(b - a), 1e-30)
        tiers = v[f[face, (k + 2) % 3]] - a
        u = tiers - np.outer(tiers @ d, d)
        u /= np.maximum(np.linalg.norm(u, axis=1, keepdims=True), 1e-30)
        e1 = u[0]
        theta = np.arctan2(np.cross(e1, u) @ d, u @ e1)
        tri = v[f[face]]
        normale = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
        # Tangent de rotation croissante en u : d × u ; l'intérieur est du côté de −normale.
        vers_plus = np.einsum("ij,ij->i", -normale, np.cross(d, u)) > 0
        rang = np.argsort(theta, kind="stable")
        position = np.empty(len(rang), dtype=np.int64)
        position[rang] = np.arange(len(rang))
        m = len(rang)
        partenaire = np.where(vers_plus, rang[(position + 1) % m], rang[(position - 1) % m])
        for i in range(m):
            j = partenaire[i]
            if i < j and partenaire[j] == i:
                p1.append(demi[i])
                p2.append(demi[j])
    return np.asarray(p1, dtype=np.int64), np.asarray(p2, dtype=np.int64)


def separer_pincements(v, f):
    """Sépare chaque pincement (arête portée par plus de deux faces, sommet où se touchent deux nappes) en dédoublant
    les sommets, sans déplacer ni retirer de face. Chaque coin (face, sommet) est réuni aux coins du même sommet dans
    les faces voisines par une arête variété (portée par exactement deux faces) ; chaque groupe devient un sommet.
    Mémoire linéaire : la réparation de MeshLab (`meshing_repair_non_manifold_edges`) dépassait 10 Go sur 135 000
    faces portant 14 arêtes non variétés (fauteuil raffiné par UltraShape, 05/12/2026)."""
    import numpy as np
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components

    v = np.asarray(v)
    f = np.asarray(f, dtype=np.int64)
    n = len(f)
    # Arêtes orientées (face, côté k : sommets k et k+1), clé non orientée.
    a = f.reshape(-1)
    b = f[:, [1, 2, 0]].reshape(-1)
    cle = np.sort(np.stack([a, b], axis=1), axis=1)
    _, inverse, compte = np.unique(cle, axis=0, return_inverse=True, return_counts=True)
    inverse = inverse.reshape(-1)
    variete = compte[inverse] == 2
    idx = np.nonzero(variete)[0]
    ordre = idx[np.argsort(inverse[idx], kind="stable")]
    h1, h2 = ordre[0::2], ordre[1::2]                     # les deux demi-arêtes de chaque arête variété
    # Arête portée par plus de deux faces (deux volumes qui se touchent le long d'une arête) : autour de l'arête, chaque
    # face est appariée à sa voisine angulaire du côté opposé à sa normale (l'intérieur de son volume) ; l'appariement
    # mutuel referme chaque volume séparément. Une face sans partenaire mutuel reste seule (bord libre).
    p1, p2 = _paires_autour_des_aretes(v, f, inverse, compte)
    h1, h2 = np.concatenate([h1, p1]), np.concatenate([h2, p2])
    face1, k1 = h1 // 3, h1 % 3
    face2, k2 = h2 // 3, h2 % 3
    coin = lambda face, k: face * 3 + k                    # noqa: E731
    # Coin du sommet a de h1 : (face1, k1) ; dans face2 ce sommet est en k2 si l'arête est de même sens, sinon k2+1.
    meme_sens = f[face1, k1] == f[face2, k2]
    a2 = np.where(meme_sens, k2, (k2 + 1) % 3)
    b2 = np.where(meme_sens, (k2 + 1) % 3, k2)
    lignes = np.concatenate([coin(face1, k1), coin(face1, (k1 + 1) % 3)])
    colonnes = np.concatenate([coin(face2, a2), coin(face2, b2)])
    g = coo_matrix((np.ones(len(lignes), dtype=np.int8), (lignes, colonnes)), shape=(3 * n, 3 * n))
    _, groupe = connected_components(g, directed=False)
    nouveaux, premier = np.unique(groupe, return_index=True)
    sommet_du_groupe = a[premier]
    renumero = np.empty(groupe.max() + 1, dtype=np.int64)
    renumero[nouveaux] = np.arange(len(nouveaux))
    v2, f2 = v[sommet_du_groupe], renumero[groupe].reshape(-1, 3)
    # Reste une arête à plus de deux faces quand deux nappes se TRAVERSENT (leurs coins restent reliés par les
    # éventails des deux extrémités) : dédoubler des sommets n'y suffit pas. Les faces en trop y sont détachées :
    # leurs deux coins sur l'arête reçoivent des sommets propres (bord libre local, aucune face retirée).
    a2, b2 = f2.reshape(-1), f2[:, [1, 2, 0]].reshape(-1)
    _, inv2, compte2 = np.unique(np.sort(np.stack([a2, b2], axis=1), axis=1), axis=0, return_inverse=True,
                                 return_counts=True)
    inv2 = inv2.reshape(-1)
    reste = np.nonzero(compte2[inv2] > 2)[0]
    if len(reste):
        ordre = reste[np.argsort(inv2[reste], kind="stable")]
        rang = np.arange(len(ordre)) - np.searchsorted(inv2[ordre], inv2[ordre], side="left")
        detacher = ordre[rang >= 2]                         # les deux premières faces gardent l'arête
        coins = np.concatenate([detacher, (detacher // 3) * 3 + (detacher % 3 + 1) % 3])
        coins = np.unique(coins)
        plat = f2.reshape(-1).copy()
        nouveaux_sommets = v2[plat[coins]]
        plat[coins] = len(v2) + np.arange(len(coins))
        v2, f2 = np.concatenate([v2, nouveaux_sommets]), plat.reshape(-1, 3)
    return v2, f2


def ramener_au_budget(source: str | Path, faces_cible: int, sortie: str | Path, *, materiau=None,
                      faces_max_meshlab: int = FACES_MAX_MESHLAB) -> dict[str, Any]:
    """Le maillage raffiné décimé au nombre de faces du maillage qu'il remplace : un raffineur rend des millions de
    faces (13,7 M sur le fauteuil, 28 M avec Direct3D-V3, 05/12/2026) que la livraison ramène de toute façon au
    budget de l'export. La comparaison avant → après se fait donc à budget égal, par la même décimation quadrique que
    le nettoyage du pipeline (`mesh_sanitize._soft_clean` : normales et bords préservés), sans rien retirer d'autre.

    Au-delà de `faces_max_meshlab`, une première passe par tranches (`decimer_par_tranches`) ramène d'abord sous
    ce nombre : MeshLab comme fast_simplification tiennent des structures de plusieurs centaines d'octets par face,
    et 28 M de faces dépassaient le plafond de 10 Go (mesuré le 05/12/2026 : lecture 2,3 Go, fast_simplification
    au-delà de 10 Go). La passe finale, celle qui fixe la surface livrée, reste celle de MeshLab."""
    import gc

    import numpy as np
    import trimesh

    v, f = lire_sommets_faces(source)
    avant = int(len(f))
    if avant <= faces_cible:
        _avec_materiau(trimesh.Trimesh(v, f, process=False), materiau).export(str(sortie))
        return {"ok": True, "faces_avant": avant, "faces_apres": avant, "decime": False}
    passes = []
    if avant > faces_max_meshlab:
        intermediaire = max(int(faces_cible), int(faces_max_meshlab) // 4)
        v, f = decimer_par_tranches(v, f, intermediaire)
        passes.append({"methode": "décimation par tranches (sommets de coupe gelés)", "faces": int(len(f))})
        gc.collect()
    # Topologie préservée, puis tout pincement restant (arête ou sommet partagé par deux nappes qui se touchent,
    # entre deux mèches proches) séparé par dédoublement de sommets, sans retirer de face : une contraction
    # d'arête peut coller deux nappes voisines, et le juge lit une arête à plus de deux faces comme une surface
    # ouverte (buste de lion, 05/12/2026 : 5,7 M de faces fermées → 14 arêtes non variétés après la seule
    # décimation, cavités et équilibre non mesurables ; 0 après ces deux étapes).
    ms = _decimer_meshlab(v, f, faces_cible)
    del v, f
    gc.collect()
    c = ms.current_mesh()
    r = trimesh.Trimesh(*separer_pincements(c.vertex_matrix(), c.face_matrix()), process=False)
    passes.append({"methode": "pymeshlab quadric_edge_collapse (topologie préservée, pincements séparés)",
                   "faces": int(len(r.faces))})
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
    # L'instrument choisi ne mesure rien sur cette demande (ni vérité terrain ni contrôle de fidélité, buste de lion
    # du 05/12/2026) : alors aucun candidat ne pourrait jamais progresser. Toutes les mesures de la demande décident :
    # aucune ne peut reculer et une au moins doit progresser.
    presents = {c.get("instrument") for v in (avant, apres) for c in _controles(v).values()}
    if not presents & set(decisifs):
        decisifs = tuple(sorted(i for i in presents if i))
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
