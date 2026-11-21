"""Ne garder d'une surface remaillée que ce qui se voit de l'extérieur.

Le défaut (21/11/2026). L'instrument `juge_3d.impression` a mesuré que cinq livraisons sur sept sont des coques
doubles : deux feuillets à 0,02 à 0,2 % de la taille l'un de l'autre. La cause est dans le remaillage du
générateur (`cumesh.remeshing.remesh_narrow_band_dc`) : il extrait l'isosurface d'une distance NON SIGNÉE à la
surface décodée, donc toujours ses deux côtés, et la surface décodée porte elle-même des couches internes. Mesuré
sur le maillage décodé d'un personnage (6,9 millions de faces après remaillage) : 28 % seulement de l'aire se
voit de l'extérieur, la mesure convergeant de 27,5 % à 28,6 % entre 64 et 1 024 directions de vue. Le reste — 72 %
des triangles et, après dépliage, de la texture — est dépensé sur des parois que personne ne verra jamais, et fait
du modèle une coque qu'aucune trancheuse n'imprime.

La loi, sans rien savoir du sujet : **une face est gardée si au moins une direction de vue la montre**.

1. La surface est dessinée depuis des directions réparties sur la sphère (spirale de Fibonacci), en projection
   parallèle, avec un tampon de profondeur ; chaque face qui gagne au moins un pixel est vue.
2. Seules les faces OPAQUES cachent ce qui est derrière elles. Une face que l'appelant déclare non occultante
   (matière qui laisse passer la lumière) ne cache rien et est toujours gardée : ce qu'un verre contient reste.
3. Les faces qui touchent une face vue sont gardées aussi (un anneau de voisines) : une facette rasante qui n'a
   gagné aucun pixel n'ouvre pas un trou d'épingle dans la paroi visible.
4. Rien n'est retiré si la mesure se contredit (aucune face vue, ou presque tout retiré d'une surface que le
   dessin ne couvre pas) : le module le dit et rend la surface telle quelle.

Un objet réellement creux garde sa cavité (elle se voit par son ouverture) ; un feuillet mince garde ses deux
faces (les deux se voient). Les trous que le retrait laisse au fond des plis sont, par construction, hors de vue.

Le dessin se fait sur la carte graphique (nvdiffrast, déjà utilisé par l'export pour cuire la texture). Le
dessinateur est un paramètre : les tests en injectent un petit, en numpy, pour prouver la loi sans carte.
"""
from __future__ import annotations

import time
from typing import Any, Callable

import numpy as np

SCHEMA = "aurora.paroi-exterieure.v2"
# Mesuré le 21/11/2026 sur 6,9 millions de faces : la part d'aire vue passe de 0,275 (64 directions) à 0,280
# (256) puis 0,286 (1 024) ; à 256 directions le dessin prend 2,8 s et l'anneau de voisines rattrape l'écart.
DIRECTIONS = 256
# Côté de l'image d'un dessin. Une face du remaillage mesure environ 1/768 de la taille ; à 2 048 pixels sur le
# diamètre, elle couvre plus de deux pixels de côté vue de face. Mesuré : 0,280 à 2 048 contre 0,283 à 4 096.
RESOLUTION = 2048
# Sous cette part de faces vues, le dessin n'a pas couvert la surface (échelle, cadrage ou dessinateur en défaut) :
# une surface fermée montre au moins l'un de ses deux côtés, donc au moins un quart de ses faces même en coque
# double à couches internes (mesuré : 0,28 sur le cas le plus chargé).
PART_VUE_MINIMALE = 0.05


def directions_de_vue(nombre: int) -> np.ndarray:
    """`nombre` directions unitaires réparties sur la sphère (spirale de Fibonacci)."""
    if nombre < 1:
        raise ValueError("au moins une direction de vue")
    i = np.arange(nombre, dtype=np.float64) + 0.5
    colatitude = np.arccos(1.0 - 2.0 * i / nombre)
    longitude = np.pi * (1.0 + 5.0 ** 0.5) * i
    return np.stack([np.cos(longitude) * np.sin(colatitude), np.sin(longitude) * np.sin(colatitude),
                     np.cos(colatitude)], axis=1)


def _repere(direction: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    appui = np.array([0.0, 0.0, 1.0]) if abs(direction[2]) < 0.9 else np.array([1.0, 0.0, 0.0])
    x = np.cross(appui, direction)
    x /= np.linalg.norm(x)
    return x, np.cross(direction, x)


def dessiner_en_numpy(sommets: np.ndarray, faces: np.ndarray, direction: np.ndarray, centre: np.ndarray,
                      rayon: float, resolution: int) -> np.ndarray:
    """Indices des faces qui gagnent un pixel, vues le long de `direction` (tampon de profondeur, projection
    parallèle). Dessinateur de référence, lent : il sert aux tests et aux petits maillages."""
    x, y = _repere(direction)
    p = sommets - centre
    u = ((p @ x) / rayon * 0.5 + 0.5) * resolution
    v = ((p @ y) / rayon * 0.5 + 0.5) * resolution
    z = p @ direction
    profondeur = np.full((resolution, resolution), np.inf)
    gagnante = np.full((resolution, resolution), -1, dtype=np.int64)
    for indice, (a, b, c) in enumerate(faces):
        xs, ys = np.array([u[a], u[b], u[c]]), np.array([v[a], v[b], v[c]])
        x0, x1 = int(max(np.floor(xs.min()), 0)), int(min(np.ceil(xs.max()), resolution - 1))
        y0, y1 = int(max(np.floor(ys.min()), 0)), int(min(np.ceil(ys.max()), resolution - 1))
        if x1 < x0 or y1 < y0:
            continue
        aire = (xs[1] - xs[0]) * (ys[2] - ys[0]) - (xs[2] - xs[0]) * (ys[1] - ys[0])
        if aire == 0.0:
            continue
        gx, gy = np.meshgrid(np.arange(x0, x1 + 1) + 0.5, np.arange(y0, y1 + 1) + 0.5, indexing="xy")
        w0 = ((xs[1] - gx) * (ys[2] - gy) - (xs[2] - gx) * (ys[1] - gy)) / aire
        w1 = ((xs[2] - gx) * (ys[0] - gy) - (xs[0] - gx) * (ys[2] - gy)) / aire
        w2 = 1.0 - w0 - w1
        dedans = (w0 >= 0) & (w1 >= 0) & (w2 >= 0)
        if not dedans.any():
            continue
        zz = w0 * z[a] + w1 * z[b] + w2 * z[c]
        zone_p = profondeur[y0:y1 + 1, x0:x1 + 1]
        zone_g = gagnante[y0:y1 + 1, x0:x1 + 1]
        devant = dedans & (zz < zone_p)
        zone_p[devant] = zz[devant]
        zone_g[devant] = indice
    return np.unique(gagnante[gagnante >= 0])


def _dessinateur_carte():
    """Dessinateur sur carte graphique (nvdiffrast) : rend une fonction de même contrat que `dessiner_en_numpy`
    mais qui reçoit et rend des tenseurs torch déjà sur la carte."""
    import nvdiffrast.torch as dr
    import torch

    contexte = dr.RasterizeCudaContext()

    def dessiner(sommets, faces, direction, centre, rayon, resolution):
        d = torch.as_tensor(direction, dtype=sommets.dtype, device=sommets.device)
        x, y = (torch.as_tensor(a, dtype=sommets.dtype, device=sommets.device) for a in _repere(np.asarray(direction)))
        p = sommets - centre
        clip = torch.stack([(p @ x) / rayon, (p @ y) / rayon, (p @ d) / rayon, torch.ones_like(p[:, 0])], dim=1)[None]
        image, _ = dr.rasterize(contexte, clip, faces, resolution=[resolution, resolution])
        ids = image[0, ..., 3].long().reshape(-1)
        return torch.unique(ids[ids > 0] - 1)

    return dessiner


def faces_vues(sommets: Any, faces: Any, *, occultantes: Any = None, directions: int | None = None,
               resolution: int | None = None, dessiner: Callable[..., Any] | None = None) -> dict[str, Any]:
    """Masque des faces qu'au moins une direction de vue montre.

    `occultantes` : masque des faces qui cachent ce qui est derrière elles (toutes par défaut). Une face non
    occultante est toujours vue et n'est pas dessinée. `dessiner` : dessinateur injecté ; par défaut la carte
    graphique si les tableaux y sont (tenseurs torch), sinon le dessinateur numpy.
    """
    directions = DIRECTIONS if directions is None else directions
    resolution = RESOLUTION if resolution is None else resolution
    sur_carte = hasattr(sommets, "is_cuda")
    if sur_carte:
        import torch

        m = int(faces.shape[0])
        vues = torch.zeros(m, dtype=torch.bool, device=faces.device)
        occ = torch.ones(m, dtype=torch.bool, device=faces.device) if occultantes is None else torch.as_tensor(
            occultantes, dtype=torch.bool, device=faces.device)
        vues |= ~occ
        indices = torch.nonzero(occ, as_tuple=False).reshape(-1)
        # Le dessinateur de la carte ne prend que des positions en simple précision et des indices sur 32 bits.
        sommets = sommets.float()
        a_dessiner = faces[indices].int().contiguous()
        bas, haut = sommets.min(dim=0).values, sommets.max(dim=0).values
        centre, rayon = 0.5 * (bas + haut), float(0.5 * (haut - bas).norm()) * 1.02
        dessiner = dessiner or _dessinateur_carte()
    else:
        s = np.asarray(sommets, dtype=np.float64)
        f = np.asarray(faces, dtype=np.int64).reshape(-1, 3)
        m = len(f)
        vues = np.zeros(m, dtype=bool)
        occ = np.ones(m, dtype=bool) if occultantes is None else np.asarray(occultantes, dtype=bool)
        vues |= ~occ
        indices = np.flatnonzero(occ)
        a_dessiner = f[indices]
        centre, rayon = 0.5 * (s.min(axis=0) + s.max(axis=0)), float(0.5 * np.linalg.norm(np.ptp(s, axis=0))) * 1.02
        sommets = s
        dessiner = dessiner or dessiner_en_numpy
    if m == 0 or not rayon > 0:
        raise ValueError("surface vide ou sans étendue")
    if len(a_dessiner):
        for direction in directions_de_vue(directions):
            gagnantes = dessiner(sommets, a_dessiner, direction, centre, rayon, resolution)
            vues[indices[gagnantes]] = True
    return {"vues": vues, "occultantes": int(occ.sum()), "faces": m}


def _anneau(faces: Any, vues: Any) -> Any:
    """Les faces vues, et celles qui partagent un sommet avec une face vue."""
    if hasattr(faces, "is_cuda"):
        import torch

        touche = torch.zeros(int(faces.max()) + 1, dtype=torch.bool, device=faces.device)
        touche[faces[vues].reshape(-1).long()] = True
        return touche[faces.long()].any(dim=1)
    touche = np.zeros(int(faces.max()) + 1, dtype=bool)
    touche[faces[vues].reshape(-1)] = True
    return touche[faces].any(axis=1)


def garder_le_visible(sommets: Any, faces: Any, *, occultantes: Any = None, directions: int | None = None,
                      resolution: int | None = None, dessiner: Callable[..., Any] | None = None) -> dict[str, Any]:
    """Retire les faces qu'aucune direction ne montre. Rend {"sommets", "faces", "gardees", "rapport"} dans le type
    reçu (numpy, ou tenseurs torch sur la carte). `rapport["retire"]` dit si quelque chose a été retiré ; sinon
    `rapport["motif"]` dit pourquoi et la surface est rendue telle quelle."""
    debut = time.monotonic()
    directions = DIRECTIONS if directions is None else directions
    resolution = RESOLUTION if resolution is None else resolution
    sur_carte = hasattr(sommets, "is_cuda")
    mesure = faces_vues(sommets, faces, occultantes=occultantes, directions=directions, resolution=resolution,
                        dessiner=dessiner)
    vues, m = mesure["vues"], mesure["faces"]
    f = faces if sur_carte else np.asarray(faces, dtype=np.int64).reshape(-1, 3)
    part_vue = float(vues.float().mean()) if sur_carte else float(vues.mean())
    rapport: dict[str, Any] = {"schema": SCHEMA, "faces": m, "faces_occultantes": mesure["occultantes"],
                               "directions": int(directions), "resolution": int(resolution),
                               "part_des_faces_vues": round(part_vue, 6), "retire": False}
    tout = {"sommets": sommets, "faces": faces, "gardees": None, "rapport": rapport}
    if part_vue < PART_VUE_MINIMALE:
        rapport["motif"] = ("%.4f des faces vues seulement : le dessin n'a pas couvert la surface, rien n'est retiré"
                            % part_vue)
        rapport["duree_s"] = round(time.monotonic() - debut, 2)
        return tout
    gardees = _anneau(f, vues)
    part_gardee = float(gardees.float().mean()) if sur_carte else float(gardees.mean())
    rapport["part_des_faces_gardees"] = round(part_gardee, 6)
    if part_gardee >= 1.0:
        rapport["motif"] = "toutes les faces se voient ou touchent une face vue : rien à retirer"
        rapport["duree_s"] = round(time.monotonic() - debut, 2)
        return tout
    f2 = f[gardees]
    if sur_carte:
        import torch

        utilises, inverse = torch.unique(f2.reshape(-1).long(), return_inverse=True)
        sommets2, faces2 = sommets[utilises], inverse.reshape(-1, 3).to(faces.dtype)
    else:
        utilises, inverse = np.unique(f2.reshape(-1), return_inverse=True)
        sommets2, faces2 = np.asarray(sommets)[utilises], inverse.reshape(-1, 3)
    rapport.update({"retire": True, "faces_gardees": int(f2.shape[0]), "sommets_gardes": int(utilises.shape[0]),
                    "duree_s": round(time.monotonic() - debut, 2)})
    return {"sommets": sommets2, "faces": faces2, "gardees": gardees, "correspondance": utilises, "rapport": rapport}


# ------------------------------------------------------------------------------------------- dans l'export natif

def trier_le_decode(sommets: Any, faces: Any, journal: list | None = None) -> tuple[Any, Any]:
    """Le maillage décodé sans ses faces invisibles (branche de l'export sans remaillage). Mesuré le 21/11/2026 :
    le maillage décodé lui-même n'est vu qu'à 42 à 61 % de son aire. Une panne laisse le maillage tel quel et
    l'écrit au journal."""
    trace: dict[str, Any] = {"etape": "maillage décodé"}
    if journal is not None:
        journal.append(trace)
    try:
        if hasattr(sommets, "is_cuda") and not sommets.is_cuda:
            # L'export porte de toute façon le maillage sur la carte ; le dessin en a besoin dès maintenant.
            sommets, faces = sommets.cuda(), faces.cuda()
        tri = garder_le_visible(sommets, faces)
        trace.update(tri["rapport"])
        return tri["sommets"], tri["faces"]
    except Exception as erreur:  # noqa: BLE001 - l'export continue sur le maillage d'origine
        trace["panne"] = "%s: %s" % (type(erreur).__name__, erreur)
        return sommets, faces


def _plus_proches_par_bvh(bvh: Any, sommets: Any, faces: Any) -> Callable[[Any], Any]:
    """Projection d'un point sur la surface d'origine, comme le fait le remailleur pour son recollage."""
    def projeter(points: Any) -> Any:
        _, face, uvw = bvh.unsigned_distance(points, return_uvw=True)
        return (sommets[faces[face.long()].long()] * uvw.unsqueeze(-1)).sum(dim=1)
    return projeter


def remailler_puis_trier(remaillage: Callable[..., Any], sommets: Any, faces: Any, *args: Any,
                         journal: list | None = None, plus_proches: Callable[[Any], Any] | None = None,
                         **kwargs: Any) -> tuple[Any, Any]:
    """Appelle le remaillage par bande SANS recollage, retire les faces invisibles, puis recolle comme lui.

    Le tri se fait avant le recollage : les deux feuillets sont alors à une bande de part et d'autre de la surface
    d'origine, et le tampon de profondeur les départage sans ambiguïté ; une fois recollés à 94 %, ils sont à un
    dixième de voxel l'un de l'autre. Le recollage est celui du remailleur (même projection, même part). Une panne
    du tri laisse les deux feuillets, comme avant, et l'écrit au journal.
    """
    import inspect

    lies = inspect.signature(remaillage).bind(sommets, faces, *args, **kwargs)
    recollage = float(lies.arguments.get("project_back", 0) or 0)
    lies.arguments["project_back"] = 0
    points, triangles = remaillage(*lies.args, **lies.kwargs)
    trace: dict[str, Any] = {"etape": "remaillage par bande", "recollage": recollage}
    if journal is not None:
        journal.append(trace)
    try:
        tri = garder_le_visible(points, triangles)
        trace.update(tri["rapport"])
        points, triangles = tri["sommets"], tri["faces"]
    except Exception as erreur:  # noqa: BLE001 - l'export continue sur les deux feuillets
        trace["panne"] = "%s: %s" % (type(erreur).__name__, erreur)
    if recollage > 0:
        if plus_proches is None:
            bvh = lies.arguments.get("bvh")
            if bvh is None:
                import cumesh

                bvh = cumesh.cuBVH(sommets, faces)
            plus_proches = _plus_proches_par_bvh(bvh, sommets, faces)
        points = points - recollage * (points - plus_proches(points))
    return points, triangles


class _Remaillage:
    """État de l'encadrement du remaillage : le journal de ce qui est mesuré et retiré."""

    def __init__(self, journal: list | None):
        self.journal = journal if journal is not None else []


def remaillage_sans_l_invisible(journal: list | None = None, module: Any = None):
    """Encadre `cumesh.remeshing.remesh_narrow_band_dc` (ou celui de `module`, pour les tests) le temps du bloc :
    chaque remaillage par bande rend sa surface sans les faces invisibles. La fonction d'origine est rétablie à la
    sortie. Un autre encadrement posé pendant le bloc (résolution plus fine) se compose avec celui-ci."""
    import contextlib

    @contextlib.contextmanager
    def bloc():
        cible = module
        if cible is None:
            import cumesh

            cible = cumesh.remeshing
        origine = cible.remesh_narrow_band_dc
        etat = _Remaillage(journal)

        def remailler(sommets: Any, faces: Any, *args: Any, **kwargs: Any) -> tuple[Any, Any]:
            return remailler_puis_trier(origine, sommets, faces, *args, journal=etat.journal, **kwargs)

        cible.remesh_narrow_band_dc = remailler
        try:
            yield etat
        finally:
            cible.remesh_narrow_band_dc = origine

    return bloc()


def resume(journal: list) -> dict[str, Any] | None:
    """Ce que le dernier tri du journal a mesuré, en peu de champs, pour l'audit du pipeline."""
    traces = [t for t in journal or [] if isinstance(t, dict)]
    if not traces:
        return None
    t = traces[-1]
    return {"tris": len(traces), "etape": t.get("etape"), "faces": t.get("faces"),
            "part_des_faces_vues": t.get("part_des_faces_vues"), "faces_gardees": t.get("faces_gardees"),
            "retire": t.get("retire"), "motif": t.get("motif"), "panne": t.get("panne"), "duree_s": t.get("duree_s")}


# ----------------------------------------------------------------------------------------- comparaison rejouable

def comparer_sur_un_maillage_decode(decode: str, sortie: str, *, resolution_remaillage: int = 768,
                                    faces_cible: int = 650_000, recollage: float = 0.94) -> dict[str, Any]:
    """Rejoue la chaîne géométrique de l'export sur un maillage décodé gardé par AURORA_TRELLIS2_GARDER_DECODE,
    avec et sans le retrait des faces invisibles, et mesure les deux résultats.

    La chaîne est celle de `o_voxel.postprocess.to_glb` (bouchage, remaillage par bande, recollage, simplification,
    nettoyage, bouchage, orientation). Écrit `<nom>_double.glb` et `<nom>_visible.glb` dans `sortie` et rend, pour
    chacun : faces, part des faces vues de l'extérieur, aire totale et aire vue, arête médiane, étanchéité et volume
    signé, puis l'écart entre les deux surfaces. Demande la carte graphique (cumesh, nvdiffrast).
    """
    from pathlib import Path

    import cumesh
    import torch
    import trimesh
    from scipy.spatial import cKDTree

    debut = time.monotonic()
    nom = Path(decode).name.replace("_mesh_decode.npz", "").replace(".npz", "")
    dossier = Path(sortie)
    dossier.mkdir(parents=True, exist_ok=True)
    lu = np.load(decode)
    v0 = torch.from_numpy(lu["vertices"]).float().cuda()
    f0 = torch.from_numpy(lu["faces"].astype(np.int32)).cuda()
    maillage = cumesh.CuMesh()
    maillage.init(v0, f0)
    maillage.fill_holes(max_hole_perimeter=2.5)
    v, f = maillage.read()
    bvh = cumesh.cuBVH(v, f)
    bande = 1.0
    echelle = (resolution_remaillage + 3 * bande) / resolution_remaillage

    def recoller(points):
        _, face, uvw = bvh.unsigned_distance(points, return_uvw=True)
        proches = (v[f[face.long()].long()] * uvw.unsqueeze(-1)).sum(dim=1)
        return points - recollage * (points - proches)

    def finir(points, triangles):
        m = cumesh.CuMesh()
        m.init(points.contiguous(), triangles.contiguous().int())
        m.simplify(faces_cible, verbose=False)
        m.remove_duplicate_faces()
        m.repair_non_manifold_edges()
        m.remove_small_connected_components(1e-4)
        m.fill_holes(max_hole_perimeter=2.5)
        m.unify_face_orientations()
        return m.read()

    def mesurer(points, triangles, chemin):
        tri = points[triangles.long()]
        aires = 0.5 * torch.linalg.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0]).norm(dim=1)
        vues = faces_vues(points, triangles.int())["vues"]
        sur_disque = trimesh.Trimesh(points.cpu().numpy(), triangles.cpu().numpy(), process=False)
        sur_disque.export(chemin)
        return {"fichier": str(chemin), "faces": int(triangles.shape[0]),
                "part_des_faces_vues": round(float(vues.float().mean()), 4),
                "aire": round(float(aires.sum()), 4), "aire_vue": round(float(aires[vues].sum()), 4),
                "arete_mediane": round(float((tri[:, 1] - tri[:, 0]).norm(dim=1).median()), 6),
                "etanche": bool(sur_disque.is_watertight), "volume_signe": round(float(sur_disque.volume), 5)}, sur_disque

    V, F = cumesh.remeshing.remesh_narrow_band_dc(v, f, center=torch.zeros(3, device="cuda"), scale=echelle,
                                                  resolution=resolution_remaillage, band=bande, project_back=0,
                                                  bvh=bvh)
    rapport: dict[str, Any] = {"schema": SCHEMA, "decode": str(decode), "faces_decodees": int(f.shape[0]),
                               "faces_de_la_bande": int(F.shape[0])}
    rapport["double"], double = mesurer(*finir(recoller(V.clone()), F), dossier / (nom + "_double.glb"))
    tri = garder_le_visible(V, F)
    rapport["tri"] = tri["rapport"]
    rapport["visible"], visible = mesurer(*finir(recoller(tri["sommets"].clone()), tri["faces"]),
                                          dossier / (nom + "_visible.glb"))

    def nuage(m, nombre):
        points, _ = trimesh.sample.sample_surface(m, nombre, seed=0)
        return np.asarray(points)

    taille = float(np.ptp(np.asarray(double.vertices), axis=0).max())
    ecarts, _ = cKDTree(nuage(double, 2_000_000)).query(nuage(visible, 300_000), workers=-1)
    rapport["ecart_de_la_version_visible_a_la_version_double"] = {
        "taille": round(taille, 5), **{nom_q: round(float(np.quantile(ecarts, q)) / taille, 6) for nom_q, q in (
            ("mediane", 0.5), ("p95", 0.95), ("p99", 0.99), ("p999", 0.999), ("max", 1.0))}}
    rapport["duree_s"] = round(time.monotonic() - debut, 1)
    rapport["memoire_carte_pic_go"] = round(torch.cuda.max_memory_allocated() / 1e9, 2)
    (dossier / (nom + "_comparaison.json")).write_text(__import__("json").dumps(rapport, ensure_ascii=False, indent=1),
                                                       encoding="utf-8")
    return rapport


def main(arguments: list[str] | None = None) -> int:
    import argparse
    import json

    a = argparse.ArgumentParser(description="Comparer l'export avec et sans le retrait des faces invisibles")
    a.add_argument("decode", nargs="+", help="maillage(s) décodé(s) gardé(s) par AURORA_TRELLIS2_GARDER_DECODE")
    a.add_argument("--sortie", required=True)
    args = a.parse_args(arguments)
    for decode in args.decode:
        r = comparer_sur_un_maillage_decode(decode, args.sortie)
        print(json.dumps({k: r[k] for k in ("decode", "faces_de_la_bande", "double", "tri", "visible",
                                            "ecart_de_la_version_visible_a_la_version_double", "duree_s")},
                         ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
