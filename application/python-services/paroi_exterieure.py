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

import sys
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
    return np.unique(dessiner_pixels_en_numpy(sommets, faces, direction, centre, rayon, resolution))


def dessiner_pixels_en_numpy(sommets: np.ndarray, faces: np.ndarray, direction: np.ndarray, centre: np.ndarray,
                             rayon: float, resolution: int) -> np.ndarray:
    """Comme `dessiner_en_numpy`, mais une entrée par pixel couvert : l'indice de la face qui le gagne. Le compte
    des pixels de chaque face est ce qui départage son endroit et son envers (`cotes_vus`). Le regard va le long
    de `direction` : le point de plus petit p·d est devant."""
    image = dessiner_image_en_numpy(sommets, faces, direction, centre, rayon, resolution)
    return image[image >= 0]


def dessiner_image_en_numpy(sommets: np.ndarray, faces: np.ndarray, direction: np.ndarray, centre: np.ndarray,
                            rayon: float, resolution: int) -> np.ndarray:
    """L'image entière, pixel par pixel (resolution² entrées, ligne après ligne) : l'indice de la face qui gagne le
    pixel, −1 pour le fond. Deux images de la même direction, du même centre et du même rayon se comparent pixel à
    pixel : c'est ce qui dit ce que découvre le retrait d'une face (`_pixels_decouverts`)."""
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
    return gagnante.reshape(-1)


def _dessinateur_carte(pixels: bool = False, image: bool = False):
    """Dessinateur sur carte graphique (nvdiffrast) : rend une fonction de même contrat que `dessiner_en_numpy`
    (ou `dessiner_pixels_en_numpy` si `pixels`, `dessiner_image_en_numpy` si `image`) mais qui reçoit et rend des
    tenseurs torch déjà sur la carte."""
    import nvdiffrast.torch as dr
    import torch

    contexte = dr.RasterizeCudaContext()

    def dessiner(sommets, faces, direction, centre, rayon, resolution):
        d = torch.as_tensor(direction, dtype=sommets.dtype, device=sommets.device)
        x, y = (torch.as_tensor(a, dtype=sommets.dtype, device=sommets.device) for a in _repere(np.asarray(direction)))
        p = sommets - centre
        clip = torch.stack([(p @ x) / rayon, (p @ y) / rayon, (p @ d) / rayon, torch.ones_like(p[:, 0])], dim=1)[None]
        rendu, _ = dr.rasterize(contexte, clip, faces, resolution=[resolution, resolution])
        ids = rendu[0, ..., 3].long().reshape(-1)
        if image:
            return ids - 1
        ids = ids[ids > 0] - 1
        return ids if pixels else torch.unique(ids)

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


def _anneau_par_arete(faces: Any, vues: Any) -> Any:
    """Les faces vues, celles qui partagent avec une face vue une arête VARIÉTÉ (portée par deux faces exactement),
    et celles dont deux arêtes au moins bordent une face vue, quelle que soit l'arête. Une face qui ne touche la
    paroi vue que par un sommet, ou par une seule arête où se croisent plus de deux faces (jonction d'une couche
    interne avec la paroi), n'est pas gardée. Une facette rasante bordée de faces vues sur deux côtés ou plus
    comble un creux de la paroi vue, même quand ses arêtes portent aussi une couche interne : la retirer ouvrirait
    un trou d'épingle (loi 3)."""
    if hasattr(faces, "is_cuda"):
        import torch

        f = faces.long()
        n = int(f.max()) + 1
        a, b = f.reshape(-1), f[:, [1, 2, 0]].reshape(-1)
        _, arete, compte = torch.unique(torch.minimum(a, b) * n + torch.maximum(a, b), return_inverse=True,
                                        return_counts=True)
        touchee = torch.zeros(int(compte.shape[0]), dtype=torch.bool, device=f.device)
        touchee[arete.reshape(-1, 3)[vues].reshape(-1)] = True
        bord_vu = touchee[arete].reshape(-1, 3)
        return vues | ((compte[arete] == 2).reshape(-1, 3) & bord_vu).any(dim=1) | (bord_vu.sum(dim=1) >= 2)
    f = np.asarray(faces, dtype=np.int64)
    n = int(f.max()) + 1
    a, b = f.reshape(-1), f[:, [1, 2, 0]].reshape(-1)
    _, arete, compte = np.unique(np.minimum(a, b) * n + np.maximum(a, b), return_inverse=True, return_counts=True)
    touchee = np.zeros(len(compte), dtype=bool)
    touchee[arete.reshape(-1, 3)[vues].reshape(-1)] = True
    bord_vu = touchee[arete].reshape(-1, 3)
    return vues | ((compte[arete] == 2).reshape(-1, 3) & bord_vu).any(axis=1) | (bord_vu.sum(axis=1) >= 2)


ANNEAUX = {"sommet": _anneau, "arête": _anneau_par_arete}


def garder_le_visible(sommets: Any, faces: Any, *, occultantes: Any = None, directions: int | None = None,
                      resolution: int | None = None, dessiner: Callable[..., Any] | None = None,
                      anneau: str = "sommet") -> dict[str, Any]:
    """Retire les faces qu'aucune direction ne montre. Rend {"sommets", "faces", "gardees", "rapport"} dans le type
    reçu (numpy, ou tenseurs torch sur la carte). `rapport["retire"]` dit si quelque chose a été retiré ; sinon
    `rapport["motif"]` dit pourquoi et la surface est rendue telle quelle. `anneau` : les voisines gardées avec les
    faces vues, par « sommet » partagé ou par « arête » variété partagée (`ANNEAUX`)."""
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
    gardees = ANNEAUX[anneau](f, vues)
    rapport["anneau"] = anneau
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


# ------------------------------------------------------------------------- côté par lequel chaque face est vue

def _couches(occultantes: Any, m: int) -> list[np.ndarray]:
    """Les faces à dessiner ensemble : les opaques d'un côté, les non occultantes de l'autre. Une face non
    occultante ne cache rien aux faces opaques (loi 2) ; entre elles, elles se dessinent comme une surface à part,
    pour que chacune ait aussi ses pixels d'endroit et d'envers."""
    if occultantes is None:
        return [np.arange(m)]
    occ = np.asarray(occultantes.cpu() if hasattr(occultantes, "is_cuda") else occultantes, dtype=bool).reshape(-1)
    return [c for c in (np.flatnonzero(occ), np.flatnonzero(~occ)) if len(c)]


def cotes_vus(sommets: Any, faces: Any, *, directions: int | None = None, resolution: int | None = None,
              dessiner_pixels: Callable[..., Any] | None = None, occultantes: Any = None) -> dict[str, Any]:
    """Pixels gagnés par l'ENDROIT et par l'ENVERS de chaque face, sur toutes les directions de vue.

    L'endroit d'une face est le côté vers lequel pointe sa normale (b − a) × (c − a). Le regard va le long de
    `direction` ; une face gagnante montre son endroit quand sa normale regarde l'observateur (n · d < 0), son
    envers sinon. Une face d'une paroi fermée bien orientée n'est jamais vue par son envers : derrière elle, il y
    a la matière, que la paroi d'en face cache. `occultantes` : comme `faces_vues` ; les faces non occultantes ne
    cachent rien aux opaques et sont dessinées entre elles (`_couches`). Rend {"endroit", "envers"} (comptes par
    face, dans le type reçu).
    """
    directions = DIRECTIONS if directions is None else directions
    resolution = RESOLUTION if resolution is None else resolution
    if hasattr(sommets, "is_cuda"):
        import torch

        s = sommets.float()
        a_dessiner = faces.int().contiguous()
        t = s[a_dessiner.long()]
        normale = torch.linalg.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
        del t
        bas, haut = s.min(dim=0).values, s.max(dim=0).values
        centre, rayon = 0.5 * (bas + haut), float(0.5 * (haut - bas).norm()) * 1.02
        m = int(a_dessiner.shape[0])
        endroit = torch.zeros(m, dtype=torch.int64, device=s.device)
        envers = torch.zeros(m, dtype=torch.int64, device=s.device)
        dessiner = dessiner_pixels or _dessinateur_carte(pixels=True)
        for couche in _couches(occultantes, m):
            rang = torch.from_numpy(couche).to(s.device)
            sous = a_dessiner if len(couche) == m else a_dessiner[rang].contiguous()
            for direction in directions_de_vue(directions):
                gagnantes = rang[dessiner(s, sous, direction, centre, rayon, resolution)]
                cote = (normale @ torch.as_tensor(direction, dtype=normale.dtype, device=normale.device))[gagnantes]
                endroit += torch.bincount(gagnantes[cote < 0], minlength=m)
                envers += torch.bincount(gagnantes[cote > 0], minlength=m)
        return {"endroit": endroit, "envers": envers}
    s = np.asarray(sommets, dtype=np.float64)
    f = np.asarray(faces, dtype=np.int64).reshape(-1, 3)
    t = s[f]
    normale = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
    centre, rayon = 0.5 * (s.min(axis=0) + s.max(axis=0)), float(0.5 * np.linalg.norm(np.ptp(s, axis=0))) * 1.02
    if len(f) == 0 or not rayon > 0:
        raise ValueError("surface vide ou sans étendue")
    endroit, envers = np.zeros(len(f), np.int64), np.zeros(len(f), np.int64)
    dessiner = dessiner_pixels or dessiner_pixels_en_numpy
    for couche in _couches(occultantes, len(f)):
        for direction in directions_de_vue(directions):
            gagnantes = couche[np.asarray(dessiner(s, f[couche], direction, centre, rayon, resolution), dtype=np.int64)]
            cote = (normale @ direction)[gagnantes]
            endroit += np.bincount(gagnantes[cote < 0], minlength=len(f))
            envers += np.bincount(gagnantes[cote > 0], minlength=len(f))
    return {"endroit": endroit, "envers": envers}


# Distance (relative à la diagonale de la surface) sous laquelle deux sommets sont un seul point pour la loi.
# Origine : le juge soude le fichier livré par arrondi à une grille de 1e-6 de la diagonale (juge_3d.maillage.
# souder : deux sommets d'une même case, jusqu'à √3·1e-6 l'un de l'autre, n'en font qu'un), et l'hygiène du
# générateur puis le lissage après remaillage arrondissent les positions à 1e-5 en absolu (np.round(v, 5) : jusqu'à
# √3·1e-5 ≈ 1,7e-5, soit au plus 1,7e-5 de la diagonale pour un objet normalisé de diagonale ≥ 1). Une soudure plus
# fine que la plus grossière de l'aval laisse des copies que l'aval confond ensuite : mesuré le 28/11/2026, la
# sortie de la loi remaillée, soudée exactement, gardait 15 groupes de faces confondues et 2 paires incohérentes que
# le juge voyait (application/output/3d/juge/paroi/20261128/diagnostic/regle0_avec_remaillage_sortie_loi
# .diagnostic.json). 2e-5 de la diagonale couvre les deux, et reste au soixantième de l'arête médiane livrée.
TOLERANCE_DE_SOUDURE = 2e-5


def _souder_par_position(sommets: np.ndarray, faces: np.ndarray,
                         tolerance_relative: float = TOLERANCE_DE_SOUDURE) -> np.ndarray:
    """Les faces réindexées sur les positions distinctes. Deux sommets au même endroit (couture, ou dédoublement
    laissé par une réparation d'arête) n'en font qu'un, comme quand le juge soude le fichier livré ; deux sommets à
    moins de `tolerance_relative` × la diagonale (des sommets utilisés) aussi, par distance (indépendante du repère,
    qu'une grille d'arrondi ne serait pas). `tolerance_relative=0` : positions exactement égales seulement."""
    s = np.ascontiguousarray(sommets) + 0.0           # + 0.0 confond -0.0 et 0.0, qui n'ont pas les mêmes octets
    cle = s.view(np.dtype((np.void, s.dtype.itemsize * 3))).reshape(-1)
    _, premier, inverse = np.unique(cle, return_index=True, return_inverse=True)
    inverse = inverse.reshape(-1)
    if tolerance_relative > 0 and len(premier) > 1 and len(faces):
        from scipy.sparse import coo_matrix
        from scipy.sparse.csgraph import connected_components
        from scipy.spatial import cKDTree

        distincts = np.asarray(s, dtype=np.float64)[premier]
        utilises = np.unique(inverse[np.asarray(faces, dtype=np.int64)])
        diagonale = float(np.linalg.norm(np.ptp(distincts[utilises], axis=0)))
        if diagonale > 0:
            paires = cKDTree(distincts).query_pairs(tolerance_relative * diagonale, output_type="ndarray")
            if len(paires):
                k = len(distincts)
                graphe = coo_matrix((np.ones(len(paires)), (paires[:, 0], paires[:, 1])), shape=(k, k))
                _, groupe = connected_components(graphe, directed=False)
                inverse = groupe[inverse]
    return inverse[faces]


def _sens_cyclique(faces: np.ndarray) -> np.ndarray:
    """+1 quand la face parcourt ses trois sommets dans l'ordre cyclique croissant, −1 dans l'autre : deux faces
    qui portent les trois mêmes sommets ont le même enroulement si et seulement si elles ont le même signe."""
    a, b, c = faces[:, 0], faces[:, 1], faces[:, 2]
    return (np.sign(b - a) * np.sign(c - b) * np.sign(c - a)).astype(np.int64)


def _faces_confondues(soudees: np.ndarray, aire: np.ndarray, occultantes: np.ndarray | None = None
                      ) -> dict[str, np.ndarray]:
    """Les faces d'aire nulle, et les groupes de faces d'aire non nulle qui portent les trois mêmes sommets soudés
    (copies, de même enroulement ou d'enroulements contraires ; une face occultante et une face qui ne l'est pas
    ne se confondent pas). `groupe` : indice du groupe de chaque face (−1 pour une face d'aire nulle), `taille` :
    taille de son groupe, `sens` : `_sens_cyclique` de la face. Une face dont deux sommets se soudent compte comme
    d'aire nulle : le juge la retire en soudant, l'aval en arrondissant les positions."""
    m = len(soudees)
    nulle = ~(aire > 0) | (soudees[:, 0] == soudees[:, 1]) | (soudees[:, 1] == soudees[:, 2]) | (
        soudees[:, 0] == soudees[:, 2])
    groupe = np.full(m, -1, dtype=np.int64)
    taille = np.zeros(m, dtype=np.int64)
    rang = np.flatnonzero(~nulle)
    if len(rang):
        cle = np.sort(soudees[rang], axis=1)
        if occultantes is not None:
            cle = np.column_stack([cle, np.asarray(occultantes, dtype=np.int64)[rang]])
        _, inverse, compte = np.unique(cle, axis=0, return_inverse=True, return_counts=True)
        inverse = inverse.reshape(-1)
        groupe[rang] = inverse
        taille[rang] = compte[inverse]
    return {"nulle": nulle, "groupe": groupe, "taille": taille, "sens": _sens_cyclique(soudees)}


def _reduire_les_faces_confondues(soudees: np.ndarray, aire: np.ndarray, endroit: np.ndarray, envers: np.ndarray,
                                  occultantes: np.ndarray | None = None) -> dict[str, Any]:
    """Une seule face par triangle, avant toute nappe (règle 0 de `orienter_par_la_vue`).

    Une face d'aire nulle ne gagne aucun pixel et l'export la retire de toute façon (dépliage : faces
    dégénérées) ; elle part. Des faces qui portent les trois mêmes sommets soudés sont un seul triangle compté
    plusieurs fois : la réparation native des arêtes non variétés dédouble les sommets (même position, autre
    indice) et laisse ces copies, souvent d'enroulements contraires, qui rendent leurs arêtes multiples. Une
    arête multiple n'entre dans aucune nappe, l'incohérence qu'elle porte reste latente, et elle reparaît dès
    qu'une étape suivante ne garde qu'une copie par triangle (mesuré le 28/11/2026, application/output/3d/juge/
    paroi/20261128/). Chaque groupe garde donc UNE face, celle qui gagne le plus de pixels (puis la première) ;
    elle reçoit les pixels de tout le groupe, côté par côté (l'endroit d'une copie d'enroulement contraire est son
    envers à elle). Les copies coïncident : en retirer ne change aucun pixel, et l'orientation de la face gardée
    se décide ensuite avec sa nappe, comme pour toute autre face.

    Rend {"gardees", "endroit", "envers", "rapport"} (masque et comptes sur les faces reçues)."""
    m = len(soudees)
    conf = _faces_confondues(soudees, aire, occultantes)
    nulle, groupe, taille, sens = conf["nulle"], conf["groupe"], conf["taille"], conf["sens"]
    e = np.asarray(endroit, dtype=np.int64).copy()
    r = np.asarray(envers, dtype=np.int64).copy()
    gardees = ~nulle
    rapport: dict[str, Any] = {"faces_d_aire_nulle_retirees": int(nulle.sum()), "groupes_de_faces_confondues": 0,
                               "faces_confondues_retirees": 0, "groupes_confondus_vus_des_deux_cotes": 0,
                               "groupes_confondus_caches": 0}
    copie = taille > 1
    if copie.any():
        rang = np.flatnonzero(copie)
        g = groupe[rang]
        ordre = np.lexsort((rang, -(e + r)[rang], g))
        premiere = np.ones(len(ordre), dtype=bool)
        premiere[1:] = g[ordre][1:] != g[ordre][:-1]
        representant = np.full(int(groupe.max()) + 1, -1, dtype=np.int64)
        representant[g[ordre[premiere]]] = rang[ordre[premiere]]
        rep = representant[g]
        meme = sens[rang] == sens[rep]
        vers_endroit = np.bincount(g, weights=np.where(meme, e[rang], r[rang]), minlength=len(representant))
        vers_envers = np.bincount(g, weights=np.where(meme, r[rang], e[rang]), minlength=len(representant))
        tete = rang[ordre[premiere]]
        e[tete] = vers_endroit[g[ordre[premiere]]].astype(np.int64)
        r[tete] = vers_envers[g[ordre[premiere]]].astype(np.int64)
        gardees[rang[rang != rep]] = False
        rapport.update({"groupes_de_faces_confondues": int(len(tete)),
                        "faces_confondues_retirees": int((rang != rep).sum()),
                        "groupes_confondus_d_enroulements_contraires": int(len(np.unique(g[~meme]))),
                        "groupes_confondus_vus_des_deux_cotes": int(((e[tete] > 0) & (r[tete] > 0)).sum()),
                        "groupes_confondus_caches": int(((e[tete] + r[tete]) == 0).sum())})
    rapport["faces_gardees"] = int(gardees.sum())
    return {"gardees": gardees, "endroit": e, "envers": r, "rapport": rapport}


def _voisines_par_arete(faces: np.ndarray) -> dict[str, np.ndarray]:
    """Paires de faces qui se partagent une arête VARIÉTÉ (portée par exactement deux faces), et si elles la
    parcourent dans le même sens (orientations incohérentes) ; nombre de faces de chaque arête."""
    n = int(faces.max()) + 1 if len(faces) else 0
    a = faces.reshape(-1)
    b = faces[:, [1, 2, 0]].reshape(-1)
    cle = np.minimum(a, b) * np.int64(n) + np.maximum(a, b)
    ordre = np.argsort(cle, kind="stable")
    triee = cle[ordre]
    nouvelle = np.ones(len(triee), dtype=bool)
    nouvelle[1:] = triee[1:] != triee[:-1]
    debut = np.flatnonzero(nouvelle)
    compte = np.diff(np.append(debut, len(triee)))
    deux = debut[compte == 2]
    he1, he2 = ordre[deux], ordre[deux + 1]
    f1, f2 = he1 // 3, he2 // 3
    distinctes = f1 != f2
    he1, he2, f1, f2 = he1[distinctes], he2[distinctes], f1[distinctes], f2[distinctes]
    return {"f1": f1, "f2": f2, "meme_sens": (a[he1] < b[he1]) == (a[he2] < b[he2]), "compte": compte}


def _nappes(nombre_faces: int, f1: np.ndarray, f2: np.ndarray, meme_sens: np.ndarray) -> dict[str, np.ndarray]:
    """Nappes du revêtement double : (f, 0) et (f, 1) sont les deux orientations de la face f ; deux voisines par
    une arête variété relient des orientations cohérentes. Une nappe dont les deux orientations d'une même face
    se rejoignent n'est pas orientable (définition du juge, `juge_3d.impression`). `parite` dit dans laquelle des
    deux classes de sa nappe est l'orientation actuelle de la face."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components

    nf = int(nombre_faces)
    lignes = np.concatenate([f1, f1 + nf])
    colonnes = np.concatenate([np.where(meme_sens, f2 + nf, f2), np.where(meme_sens, f2, f2 + nf)])
    _, etiquette = connected_components(coo_matrix((np.ones(len(lignes), np.int8), (lignes, colonnes)),
                                                   shape=(2 * nf, 2 * nf)), directed=False)
    e0, e1 = etiquette[:nf], etiquette[nf:]
    return {"nappe": np.minimum(e0, e1), "parite": (e0 > e1).astype(np.int64), "non_orientable": e0 == e1}


def _propager(etat: np.ndarray, f1: np.ndarray, f2: np.ndarray, relation: np.ndarray) -> tuple[np.ndarray, int]:
    """Les faces sans décision (0) prennent, de proche en proche par les arêtes variétés, l'orientation qui les
    rend cohérentes avec leurs voisines décidées (+1 garder, −1 retourner ; `relation` vaut −1 quand les deux faces
    parcourent leur arête dans le même sens). Plusieurs voisines qui proposent : la majorité l'emporte."""
    pas = 0
    while True:
        ea, eb = etat[f1], etat[f2]
        vers_b = (ea != 0) & (eb == 0)
        vers_a = (eb != 0) & (ea == 0)
        if not (vers_b.any() or vers_a.any()):
            return etat, pas
        cible = np.concatenate([f2[vers_b], f1[vers_a]])
        valeur = np.concatenate([ea[vers_b] * relation[vers_b], eb[vers_a] * relation[vers_a]]).astype(np.int64)
        somme = np.bincount(cible, weights=valeur, minlength=len(etat))[cible]
        etat[cible] = np.where(somme > 0, 1, np.where(somme < 0, -1, valeur)).astype(etat.dtype)
        pas += 1


def _portrait_des_torsions(sommets: np.ndarray, faces: np.ndarray, a: np.ndarray, b: np.ndarray,
                           pixels: np.ndarray, aire: np.ndarray) -> dict[str, Any]:
    """Ce que sont les torsions qui restent (paires de faces voisines a[i], b[i] qui parcourent leur arête dans le
    même sens, `faces` déjà orientées) : combien de pixels gagne la moins vue des deux, et l'angle entre leurs
    normales (cosinus proche de −1 : la surface se replie sur elle-même, un aileron sans épaisseur vu des deux
    côtés ; proche de 1 : deux faces presque à plat dont l'une a été retournée seule)."""
    if not len(a):
        return {"paires": 0}
    t = sommets[faces]
    n = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
    n /= np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-30)
    cos = (n[a] * n[b]).sum(axis=1)
    faible = np.minimum(pixels[a], pixels[b])
    faces_touchees = np.unique(np.concatenate([a, b]))
    return {"paires": int(len(a)),
            "pixels_de_la_moins_vue": {"mediane": float(np.median(faible)), "p90": float(np.quantile(faible, 0.9)),
                                       "zero": int((faible == 0).sum())},
            "cos_entre_normales": {"p10": round(float(np.quantile(cos, 0.1)), 3),
                                   "mediane": round(float(np.median(cos)), 3),
                                   "p90": round(float(np.quantile(cos, 0.9)), 3),
                                   "part_sous_moins_0_5": round(float((cos < -0.5).mean()), 4),
                                   "part_au_dessus_de_0_5": round(float((cos > 0.5).mean()), 4)},
            "part_aire_des_faces_touchees": round(float(aire[faces_touchees].sum()) / (float(aire.sum()) or 1.0), 6)}


def _pixels_decouverts(sommets: np.ndarray, faces: np.ndarray, gardees: np.ndarray, essai: np.ndarray,
                       groupe: np.ndarray, soudees: np.ndarray, *, directions: int | None, resolution: int | None,
                       dessiner_image: Callable[..., Any] | None, sur_carte: bool,
                       occultantes: Any = None) -> tuple[np.ndarray, np.ndarray]:
    """Ce que découvrirait le retrait des faces `essai` d'entre les faces `gardees` (`faces` orientées).

    Chaque direction est dessinée deux fois, avec et sans les faces à l'essai (même centre, même rayon, donc pixel
    pour pixel la même image). Pour chaque pixel que gagnait une face à l'essai, on regarde ce qui le gagne une
    fois elle partie. La place est REPRISE quand c'est l'endroit d'une face du VOISINAGE de son groupe
    (`groupe[f]`) : une face qui touche par un sommet le groupe ou l'une de ses voisines (`soudees` : faces sur
    les positions soudées). Une facette rabattue recouvre la voisine dont elle est repliée et ce qui touche
    celle-ci ; la retirer montre la surface même qu'elle recouvrait. Le fond (un trou ouvert), un envers, ou une
    surface plus lointaine (un trou dans une paroi posée sur une autre) se verraient. Les faces opaques et les
    non occultantes (`occultantes`) se dessinent chacune entre elles (`_couches`). Rend, par face, les pixels
    gagnés et ceux qui se verraient."""
    directions = DIRECTIONS if directions is None else directions
    resolution = RESOLUTION if resolution is None else resolution
    m = len(faces)
    avant = np.flatnonzero(gardees)
    apres = np.flatnonzero(gardees & ~essai)
    t = sommets[faces]
    normale = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
    centre = 0.5 * (sommets.min(axis=0) + sommets.max(axis=0))
    rayon = float(0.5 * np.linalg.norm(np.ptp(sommets, axis=0))) * 1.02
    # Les sommets de chaque groupe, en clés (groupe, sommet soudé) triées : une face touche le groupe g quand
    # l'une des clés (g, ses trois sommets) y figure.
    nombre_sommets = np.int64(int(soudees.max()) + 1)
    dans = np.flatnonzero(essai)
    # Voisines du groupe : faces gardées qui partagent un sommet soudé avec l'une de ses faces.
    incidence_s = soudees[avant].reshape(-1)
    incidence_f = np.repeat(avant, 3)
    ordre = np.argsort(incidence_s, kind="stable")
    incidence_s, incidence_f = incidence_s[ordre], incidence_f[ordre]
    sommet_g = soudees[dans].reshape(-1)
    groupe_g = np.repeat(groupe[dans], 3)
    debut_v = np.searchsorted(incidence_s, sommet_g, side="left")
    fin_v = np.searchsorted(incidence_s, sommet_g, side="right")
    longueur = fin_v - debut_v
    rang_v = np.repeat(debut_v, longueur) + (np.arange(int(longueur.sum())) - np.repeat(np.cumsum(longueur) - longueur,
                                                                                         longueur))
    g_appui = np.concatenate([groupe[dans], np.repeat(groupe_g, longueur)])
    f_appui = np.concatenate([dans, incidence_f[rang_v]])
    cles = np.unique(g_appui[:, None] * nombre_sommets + soudees[f_appui])

    def touche(ancien: np.ndarray, neuf: np.ndarray) -> np.ndarray:
        k = groupe[ancien][:, None] * nombre_sommets + soudees[neuf]
        rang = np.clip(np.searchsorted(cles, k), 0, len(cles) - 1)
        return (cles[rang] == k).any(axis=1)

    gagnes, mauvais = np.zeros(m, np.int64), np.zeros(m, np.int64)
    if sur_carte:
        import torch

        appareil = torch.device("cuda")
        s = torch.from_numpy(sommets).float().to(appareil)
        c = torch.from_numpy(centre).float().to(appareil)
        dans_l_essai = torch.from_numpy(essai).to(appareil)
        dessiner = dessiner_image or _dessinateur_carte(image=True)

        def preparer(avant: np.ndarray, apres: np.ndarray) -> tuple[Any, ...]:
            # Une fois par couche : les faces passent sur la carte avant la boucle des directions.
            return (torch.from_numpy(avant).to(appareil), torch.from_numpy(apres).to(appareil),
                    torch.from_numpy(faces[avant]).int().to(appareil).contiguous(),
                    torch.from_numpy(faces[apres]).int().to(appareil).contiguous(), len(apres))

        def dessin(couche: tuple[Any, ...], direction: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
            ia, ib, fa, fb, nombre_apres = couche
            image_a = dessiner(s, fa, direction, c, rayon, resolution)
            image_b = dessiner(s, fb, direction, c, rayon, resolution) if nombre_apres else torch.full_like(image_a, -1)
            ga = torch.where(image_a >= 0, ia[image_a.clamp_min(0)], torch.full_like(image_a, -1))
            choisi = ga >= 0
            choisi[choisi.clone()] = dans_l_essai[ga[choisi]]
            neuf = image_b[choisi]
            if nombre_apres:
                neuf = torch.where(neuf >= 0, ib[neuf.clamp_min(0)], neuf)
            return ga[choisi].cpu().numpy(), neuf.cpu().numpy()
    else:
        dessiner = dessiner_image or dessiner_image_en_numpy

        def preparer(avant: np.ndarray, apres: np.ndarray) -> tuple[Any, ...]:
            return avant, apres

        def dessin(couche: tuple[Any, ...], direction: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
            avant, apres = couche
            image_a = np.asarray(dessiner(sommets, faces[avant], direction, centre, rayon, resolution), np.int64)
            image_b = (np.asarray(dessiner(sommets, faces[apres], direction, centre, rayon, resolution), np.int64)
                       if len(apres) else np.full_like(image_a, -1))
            ga = np.where(image_a >= 0, avant[np.maximum(image_a, 0)], -1)
            choisi = ga >= 0
            choisi[choisi] = essai[ga[choisi]]
            neuf = image_b[choisi]
            return ga[choisi], (np.where(neuf >= 0, apres[np.maximum(neuf, 0)], -1) if len(apres) else neuf)

    for couche in _couches(occultantes, m):
        dans_la_couche = np.zeros(m, dtype=bool)
        dans_la_couche[couche] = True
        if not (essai & dans_la_couche).any():
            continue
        prete = preparer(avant[dans_la_couche[avant]], apres[dans_la_couche[apres]])
        for direction in directions_de_vue(directions):
            ancien, neuf = dessin(prete, direction)
            if not len(ancien):
                continue
            repris = neuf >= 0
            repris[repris] = (normale[neuf[repris]] @ direction) < 0
            repris[repris] = touche(ancien[repris], neuf[repris])
            gagnes += np.bincount(ancien, minlength=m)
            mauvais += np.bincount(ancien[~repris], minlength=m)
    return gagnes, mauvais


def _faces_du_voisinage(faces_choisies: np.ndarray, soudees: np.ndarray,
                        gardees: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Couples (rang de la face choisie, face) : chaque face choisie et les faces gardées qui partagent une arête
    avec elle (variété ou non). Le voisinage se prend par les arêtes et non par les sommets : sur le rejeu du
    personnage (27/11/2026), les faces en torsion touchent souvent un sommet soudé que portent des centaines de
    faces (jusqu'à 679), et un voisinage par sommet y engloberait toute une région."""
    rang = np.flatnonzero(gardees)
    n = np.int64(int(soudees.max()) + 1)

    def aretes(f: np.ndarray) -> np.ndarray:
        a, b = f.reshape(-1), f[:, [1, 2, 0]].reshape(-1)
        return np.minimum(a, b) * n + np.maximum(a, b)

    cle = aretes(soudees[rang])
    proprio = np.repeat(rang, 3)
    ordre = np.argsort(cle, kind="stable")
    cle, proprio = cle[ordre], proprio[ordre]
    siennes = aretes(soudees[faces_choisies])
    qui = np.repeat(np.arange(len(faces_choisies)), 3)
    debut = np.searchsorted(cle, siennes, side="left")
    longueur = np.searchsorted(cle, siennes, side="right") - debut
    total = int(longueur.sum())
    rangs = np.repeat(debut, longueur) + (np.arange(total) - np.repeat(np.cumsum(longueur) - longueur, longueur))
    couples = np.unique(np.concatenate([np.arange(len(faces_choisies)) * np.int64(len(soudees)) + faces_choisies,
                                        np.repeat(qui, longueur) * np.int64(len(soudees)) + proprio[rangs]]))
    return couples // np.int64(len(soudees)), couples % np.int64(len(soudees))


def _voisinage_partage(ecartees: np.ndarray, essai: np.ndarray, soudees: np.ndarray, gardees: np.ndarray) -> np.ndarray:
    """Pour chaque face écartée, vrai si son voisinage (`_faces_du_voisinage`) partage une face avec celui d'une
    AUTRE face de l'essai : leurs retraits ont pu se gêner."""
    if not len(ecartees):
        return np.zeros(0, dtype=bool)
    qui, face = _faces_du_voisinage(essai, soudees, gardees)
    par_face = np.bincount(face, minlength=len(soudees))       # nombre de voisinages qui contiennent la face
    partage = np.zeros(len(essai), dtype=bool)
    np.logical_or.at(partage, qui, par_face[face] > 1)
    ordre = np.argsort(essai, kind="stable")
    return partage[ordre[np.searchsorted(essai[ordre], ecartees)]]


def _candidates_eloignees(candidates: np.ndarray, soudees: np.ndarray, gardees: np.ndarray) -> np.ndarray:
    """Parmi `candidates` (dans l'ordre de priorité), celles dont les voisinages ne partagent aucune face (la
    définition de `_voisinage_partage`) : chacune est jugée comme si elle partait seule. Les autres attendent le
    passage suivant."""
    qui, face = _faces_du_voisinage(candidates, soudees, gardees)
    debut = np.searchsorted(qui, np.arange(len(candidates)), side="left")
    fin = np.searchsorted(qui, np.arange(len(candidates)), side="right")
    occupe = np.zeros(len(soudees), dtype=bool)
    retenues = []
    for rang in range(len(candidates)):
        siennes = face[debut[rang]:fin[rang]]
        if occupe[siennes].any():
            continue
        occupe[siennes] = True
        retenues.append(candidates[rang])
    return np.asarray(retenues, dtype=np.int64)


def _retrait_qui_ne_se_voit_pas(sommets: np.ndarray, faces: np.ndarray, gardees: np.ndarray, candidates: np.ndarray,
                                groupe: np.ndarray, soudees: np.ndarray,
                                **dessin: Any) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Les candidates qui peuvent partir sans que rien ne se voie, par groupes entiers (`groupe[f]` : le groupe de
    la face f ; un groupe part tout entier ou reste). L'essai est refait sans les groupes refusés jusqu'à ce qu'il
    ne refuse plus rien : un groupe n'est accepté que si son retrait ne découvre rien une fois les refusés remis
    en place. Rend les pixels gagnés et ceux qui se verraient (premier essai) et les faces qui partent."""
    m = len(faces)
    essai = np.zeros(m, dtype=bool)
    essai[candidates] = True
    premier = None
    while essai.any():
        gagnes, mauvais = _pixels_decouverts(sommets, faces, gardees, essai, groupe, soudees, **dessin)
        if premier is None:
            premier = (gagnes, mauvais)
        dans = np.flatnonzero(essai)
        refuse = np.bincount(groupe[dans], weights=mauvais[dans], minlength=int(groupe.max()) + 1) > 0
        if not refuse[groupe[dans]].any():
            break
        essai[dans[refuse[groupe[dans]]]] = False
    if premier is None:
        premier = (np.zeros(m, np.int64), np.zeros(m, np.int64))
    return premier[0], premier[1], np.flatnonzero(essai)


def orienter_par_la_vue(sommets: Any, faces: Any, *, directions: int | None = None, resolution: int | None = None,
                        dessiner_pixels: Callable[..., Any] | None = None,
                        dessiner_image: Callable[..., Any] | None = None,
                        retirer_les_torsions_cachees: bool = True,
                        retirer_les_plis_vus: bool = True,
                        decision_d_un_seul_cote: bool = True,
                        couper_les_torsions_restantes: bool = True,
                        occultantes: Any = None,
                        une_face_par_triangle: bool = True) -> dict[str, Any]:
    """Tourne chaque paroi vers l'extérieur : une face vue de l'extérieur regarde son observateur.

    La loi, sans rien savoir du sujet, sur le maillage soudé (positions confondues = un sommet, comme le juge) :

    0. Une seule face par triangle (`_reduire_les_faces_confondues`) : les faces d'aire nulle partent (aucun pixel,
       et l'export les retire), chaque groupe de faces confondues (mêmes trois sommets soudés) n'en garde qu'une,
       qui porte les pixels de tout le groupe. Sans cela, les copies rendent leurs arêtes multiples, aucune nappe
       ne les traverse, et l'incohérence qu'elles cachent reparaît quand l'étape suivante n'en garde qu'une
       (mesuré le 28/11/2026 : 0 paire incohérente à la sortie de la loi, 22 à 54 dans le fichier livré).
    1. Chaque face compte les pixels gagnés par son endroit et par son envers (`cotes_vus`). Les faces que
       `occultantes` déclare non occultantes ne cachent rien aux opaques et se dessinent entre elles.
    2. Une nappe ORIENTABLE (faces liées par des arêtes variétés, sans torsion) prend, d'un bloc, l'orientation
       que réclame la majorité de ses pixels vus : chaque face ne réclame que ce de quoi son endroit (ou son
       envers) l'emporte, les pixels qui se compensent ne disent rien. Sans majorité, elle prend l'orientation
       cohérente la plus proche de l'orientation native. Une nappe n'est jamais mise en damier ; un feuillet vu
       autant des deux côtés n'a pas de dehors et garde son orientation native.
    3. Dans une nappe NON orientable (une torsion la relie à elle-même retournée, aucune orientation cohérente
       n'existe), la face vue d'un seul côté décide pour elle-même (une face de paroi opaque n'est jamais vue des
       deux) ; les autres suivent leurs voisines décidées par les arêtes variétés. L'incohérence inévitable tombe
       ainsi là où personne ne regarde.
    4. Un morceau tordu qu'aucune décision n'atteint (vu des deux côtés, ou jamais vu) reste d'un bloc : il garde
       son orientation native si elle n'a pas plus d'arêtes incohérentes que l'orientation propagée depuis sa face
       la plus vue, sinon il prend celle-ci. Sa torsion n'y fait qu'une couture, coupée par la règle 7, au lieu
       d'une torsion par face décidée sur le bruit de ses pixels.
    5. Une face qu'aucune direction ne montre et qui porte une torsion (arête variété parcourue dans le même sens
       par ses deux faces) est retirée (`retirer_les_torsions_cachees`) : la torsion cachée disparaît sans trou
       visible.
    6. Une torsion entre deux faces VUES est un pli de la surface sur elle-même (mesuré le 27/11/2026 sur le rejeu
       du personnage : 1 114 des 2 041 torsions restantes relient deux faces vues chacune d'un seul côté et
       presque superposées, cosinus médian des normales 0,93 — une facette rabattue sur sa voisine). La moins vue
       des deux est retirée si son retrait ne découvre RIEN : chacun des pixels qu'elle gagnait, sur toutes les
       directions, est alors gagné par l'endroit d'une face qui la touche (la surface qu'elle recouvrait,
       `_pixels_decouverts`). Si un seul de ses pixels montrerait le fond (un trou ouvert), un envers ou une
       surface plus lointaine, elle reste, et l'autre face de la paire est essayée à son tour ; puis les paires
       refusées sont essayées par grappes. Une torsion dont aucune face ne peut partir sans se voir reste et est
       comptée (`retirer_les_plis_vus`). On recommence jusqu'à ce qu'aucune torsion n'ait de face à retirer.
    7. Les torsions qui restent sont coupées sur leur face la moins vue (`couper_les_torsions_restantes`), sauf si
       le contrôle des plis est en panne : sans lui, rien ne dit que la coupe ne se verrait pas, et rien n'est coupé.

    `une_face_par_triangle` coupe la règle 0 (pour comparer les lois au rejeu, et pour la contre-preuve).

    Rend {"faces", "retournees", "gardees", "rapport"} dans le type reçu (`faces` : les faces gardées, orientées ;
    `retournees` et `gardees` : masques sur les faces reçues, None si rien n'a changé). Les pixels vus par l'envers
    après sont REMESURÉS sur la surface rendue (`pixels_par_l_envers_apres`) : une coupe découvre ce qui était
    derrière la face coupée.
    """
    debut = time.monotonic()
    sur_carte = hasattr(sommets, "is_cuda")
    m = int(faces.shape[0])
    rapport: dict[str, Any] = {"schema": SCHEMA, "etape": "orientation d'après la vue", "faces": m,
                               "retournees": 0, "retourne": False}
    tel_quel = {"faces": faces, "retournees": None, "gardees": None, "rapport": rapport}
    cotes = cotes_vus(sommets, faces, directions=directions, resolution=resolution, dessiner_pixels=dessiner_pixels,
                      occultantes=occultantes)
    occ = None if occultantes is None else np.asarray(
        occultantes.cpu() if hasattr(occultantes, "is_cuda") else occultantes, dtype=bool).reshape(-1)
    if sur_carte:
        e, r = cotes["endroit"].cpu().numpy(), cotes["envers"].cpu().numpy()
        s, f = sommets.double().cpu().numpy(), faces.long().cpu().numpy()
    else:
        e, r = np.asarray(cotes["endroit"]), np.asarray(cotes["envers"])
        s, f = np.asarray(sommets, np.float64), np.asarray(faces, np.int64).reshape(-1, 3)
    vus = (e + r) > 0
    rapport.update({"part_des_faces_vues": round(float(vus.mean()), 6), "pixels_par_l_envers_avant": int(r.sum()),
                    "pixels_vus": int((e + r).sum())})
    if not vus.any():
        rapport["motif"] = "aucune face vue : le dessin n'a rien couvert, l'orientation native est gardée"
        rapport["duree_s"] = round(time.monotonic() - debut, 2)
        return tel_quel
    # 0. Une seule face par triangle : les faces d'aire nulle partent, chaque groupe de faces confondues (mêmes trois
    #    sommets soudés) n'en garde qu'une, qui porte les pixels du groupe (`_reduire_les_faces_confondues`). Les
    #    nappes se calculent ensuite sur la topologie que l'export livrera, au lieu de laisser derrière des arêtes
    #    multiples une incohérence qu'une étape suivante ferait reparaître.
    t0 = s[f]
    aire0 = 0.5 * np.linalg.norm(np.cross(t0[:, 1] - t0[:, 0], t0[:, 2] - t0[:, 0]), axis=1)
    if une_face_par_triangle:
        reduction = _reduire_les_faces_confondues(_souder_par_position(s, f), aire0, e, r, occ)
    else:
        reduction = {"gardees": np.ones(m, dtype=bool), "endroit": e, "envers": r,
                     "rapport": {"une_face_par_triangle": False}}
    del t0
    rapport["faces_confondues"] = reduction["rapport"]
    m_entree = m
    entree = np.flatnonzero(reduction["gardees"])
    reduite = len(entree) < m_entree
    if not len(entree):
        rapport["motif"] = "aucune face d'aire non nulle : l'orientation native est gardée"
        rapport["duree_s"] = round(time.monotonic() - debut, 2)
        return tel_quel
    if reduite:
        f, e, r = f[entree], reduction["endroit"][entree], reduction["envers"][entree]
        occ = None if occ is None else occ[entree]
        m = len(f)
        vus = (e + r) > 0
    voisines = _voisines_par_arete(_souder_par_position(s, f))
    f1, f2, meme_sens = voisines["f1"], voisines["f2"], voisines["meme_sens"]
    nappes = _nappes(m, f1, f2, meme_sens)
    nappe, parite, tordue = nappes["nappe"], nappes["parite"], nappes["non_orientable"]
    vote = (e - r).astype(np.float64)
    t = s[f]
    aire = 0.5 * np.linalg.norm(np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]), axis=1)
    aire_totale = float(aire.sum()) or 1.0
    # 2. Nappes orientables : la classe « A » garde les faces de parité 0 et retourne celles de parité 1. Chaque
    #    face réclame, de ses pixels, la classe où son endroit l'emporte, et seulement de ce qui l'emporte (|e − r|) :
    #    les pixels qui se compensent (vus des deux côtés) ne disent rien. La nappe prend la classe que réclame la
    #    MAJORITÉ de tous ses pixels vus, sinon la classe la plus proche de l'orientation native (le plus d'aire
    #    déjà dans ce sens). Une coque fermée n'est vue que d'un côté : sa majorité est entière. Un feuillet vu
    #    autant des deux côtés n'a pas de dehors : presque tous ses pixels se compensent, l'orientation native reste.
    ouverte = ~tordue
    garder_si_a = np.where(parite == 0, 1, -1)
    vers_a_f = np.maximum(garder_si_a * vote, 0.0)
    vers_b_f = np.maximum(-garder_si_a * vote, 0.0)
    pour_a = np.bincount(nappe[ouverte], weights=vers_a_f[ouverte], minlength=2 * m)[nappe]
    pour_b = np.bincount(nappe[ouverte], weights=vers_b_f[ouverte], minlength=2 * m)[nappe]
    vu_total = np.bincount(nappe[ouverte], weights=(e + r)[ouverte].astype(np.float64), minlength=2 * m)[nappe]
    natif_a = np.bincount(nappe[ouverte], weights=(garder_si_a * aire)[ouverte], minlength=2 * m)[nappe]
    vers_a, vers_b = 2 * pour_a > vu_total, 2 * pour_b > vu_total
    par_la_vue = ouverte & (vers_a | vers_b)
    choix_a = np.where(par_la_vue, vers_a, natif_a >= 0)
    etat = np.where(ouverte, np.where(choix_a, garder_si_a, -garder_si_a), 0).astype(np.int8)
    rapport["nappes_orientables_tournees_par_la_vue"] = int(len(np.unique(nappe[par_la_vue])))
    rapport["nappes_orientables_sans_majorite"] = int(len(np.unique(nappe[ouverte & ~par_la_vue])))
    # 3. Nappes non orientables : la face vue décide, les autres suivent. Avec `decision_d_un_seul_cote`, seule
    #    une face vue d'UN côté décide (une face de paroi opaque n'est jamais vue par ses deux côtés) ; une face
    #    vue des deux côtés est dans un feuillet sans épaisseur, où la vue ne dit pas où est le dehors : elle suit
    #    ses voisines, comme une face cachée (règle 4 si aucune voisine décidée ne l'atteint).
    decide = tordue & ((e == 0) | (r == 0)) if decision_d_un_seul_cote else tordue
    etat[decide] = np.sign(vote[decide]).astype(np.int8)
    decidees = int((etat[tordue] != 0).sum())
    dans_la_torsion = tordue[f1] & tordue[f2]
    etat, pas = _propager(etat, f1[dans_la_torsion], f2[dans_la_torsion],
                          np.where(meme_sens[dans_la_torsion], -1, 1).astype(np.int8))
    # 4. Les faces d'une nappe tordue qu'aucune décision n'atteint (vues des deux côtés, ou jamais vues) : par
    #    morceau d'un seul tenant, la plus vue garde son orientation native et les autres la suivent de proche en
    #    proche. Le morceau reste cohérent d'un bloc ; l'incohérence qu'impose sa torsion tombe en une seule
    #    couture, là où les fronts se rejoignent, au lieu d'une torsion par face décidée sur le bruit de ses pixels.
    sans_decision = tordue & (etat == 0)
    graines = 0
    if sans_decision.any():
        from scipy.sparse import coo_matrix
        from scipy.sparse.csgraph import connected_components

        rang = np.flatnonzero(sans_decision)
        lien = sans_decision[f1] & sans_decision[f2]
        ia, ib = np.searchsorted(rang, f1[lien]), np.searchsorted(rang, f2[lien])
        _, morceau = connected_components(coo_matrix((np.ones(len(ia), np.int8), (ia, ib)),
                                                     shape=(len(rang), len(rang))), directed=False)
        ordre = np.lexsort((-(e + r)[rang], morceau))
        premiere = np.ones(len(ordre), dtype=bool)
        premiere[1:] = morceau[ordre][1:] != morceau[ordre][:-1]
        graine = rang[ordre[premiere]]
        etat[graine] = 1
        graines = int(len(graine))
        etat, pas_2 = _propager(etat, f1[dans_la_torsion], f2[dans_la_torsion],
                                np.where(meme_sens[dans_la_torsion], -1, 1).astype(np.int8))
        pas += pas_2
        # La couture la plus courte : l'orientation native d'un morceau est gardée telle quelle si elle laisse au
        # plus autant d'arêtes incohérentes que l'orientation propagée (une maille native déjà juste, dont la
        # seule couture est la torsion elle-même, n'est pas déplacée) ; sinon la propagée la remplace.
        incoherente_propagee = meme_sens[lien] == (etat[f1[lien]] == etat[f2[lien]])
        nombre = int(morceau.max()) + 1
        propagee = np.bincount(morceau[ia], weights=incoherente_propagee, minlength=nombre)
        native = np.bincount(morceau[ia], weights=meme_sens[lien], minlength=nombre)
        garder_natif = native <= propagee
        etat[rang[garder_natif[morceau]]] = 1
        graines = int((~garder_natif).sum())
        rapport["morceaux_tordus_natifs"] = int(garder_natif.sum())
    rapport["morceaux_tordus_reorientes_depuis_leur_face_la_plus_vue"] = graines
    rapport["faces_vues_des_deux_cotes_dans_la_torsion"] = int((tordue & (e > 0) & (r > 0)).sum())
    retournees = etat < 0
    # 5. Une torsion est une arête variété que ses deux faces parcourent dans le même sens après orientation.
    #    Là où l'une des deux faces n'est vue d'aucune direction, elle est retirée : la nappe redevient
    #    orientable sans qu'aucun trou ne se voie. Retirer une face peut rendre variété une arête qui ne l'était
    #    pas (trois faces → deux) : on recommence jusqu'à ce qu'aucune torsion ne touche une face cachée.
    # 6. Puis les plis vus : la moins vue de chaque paire part si sa place est reprise par l'endroit d'une autre.
    gardees = np.ones(m, dtype=bool)
    soudees = _souder_par_position(s, f)
    soudees[retournees] = soudees[retournees][:, [0, 2, 1]]
    orientees = np.array(f)
    orientees[retournees] = orientees[retournees][:, [0, 2, 1]]
    pixels = e + r
    refusees = np.zeros(m, dtype=bool)
    torsions_visibles, passes, passes_plis = 0, 0, 0
    grappe_essayee = np.zeros(m, dtype=bool)
    seules = False
    plis = {"essayes": 0, "retires": 0, "refuses": 0, "retires_par_grappes": 0, "pixels_repris": 0,
            "pixels_qui_se_verraient": 0, "par_passage": []}
    while retirer_les_torsions_cachees or retirer_les_plis_vus:
        rang = np.flatnonzero(gardees)
        v = _voisines_par_arete(soudees[rang])
        tordue_ici = v["meme_sens"]
        a, b = rang[v["f1"][tordue_ici]], rang[v["f2"][tordue_ici]]
        torsions_visibles = int((vus[a] & vus[b]).sum())
        cachees = np.unique(np.concatenate([a[~vus[a]], b[~vus[b]]])) if retirer_les_torsions_cachees else []
        if len(cachees):
            gardees[cachees] = False
            passes += 1
            continue
        if not retirer_les_plis_vus or not torsions_visibles:
            break
        deux_vues = vus[a] & vus[b]
        a, b = a[deux_vues], b[deux_vues]
        # D'abord une face par paire, la moins vue (puis l'autre si la première est refusée) ; quand plus aucune
        # face seule ne peut partir, les paires refusées sont essayées par grappes (faces reliées par des
        # torsions refusées), retirées ensemble : un pli à trois couches ne se défait qu'en ôtant les deux du dessus.
        moins_vue = np.where(pixels[a] <= pixels[b], a, b)
        plus_vue = np.where(pixels[a] <= pixels[b], b, a)
        candidate = np.where(~refusees[moins_vue], moins_vue, np.where(~refusees[plus_vue], plus_vue, -1))
        candidate = np.unique(candidate[candidate >= 0])
        groupe = np.full(m, -1, dtype=np.int64)
        if len(candidate):
            if seules:
                candidate = _candidates_eloignees(candidate[np.argsort(pixels[candidate], kind="stable")], soudees,
                                                  gardees)
            groupe[candidate] = np.arange(len(candidate))
            etage = "faces"
        else:
            neuves = ~grappe_essayee[a] | ~grappe_essayee[b]
            if not neuves.any():
                break
            a, b = a[neuves], b[neuves]
            from scipy.sparse import coo_matrix
            from scipy.sparse.csgraph import connected_components

            noeuds = np.unique(np.concatenate([a, b]))
            ia, ib = np.searchsorted(noeuds, a), np.searchsorted(noeuds, b)
            _, etiquette = connected_components(coo_matrix((np.ones(len(ia), np.int8), (ia, ib)),
                                                           shape=(len(noeuds), len(noeuds))), directed=False)
            groupe[noeuds] = etiquette
            grappe_essayee[noeuds] = True
            candidate = noeuds
            etage = "grappes"
        try:
            gagnes, mauvais, partants = _retrait_qui_ne_se_voit_pas(
                s, orientees, gardees, candidate, groupe, soudees, directions=directions, resolution=resolution,
                dessiner_image=dessiner_image, sur_carte=sur_carte, occultantes=occ)
        except Exception as erreur:  # noqa: BLE001 - les plis restent, l'orientation est gardée
            plis["panne"] = "%s: %s" % (type(erreur).__name__, erreur)
            break
        # Toutes les candidates d'un passage sont essayées ensemble. Une candidate écartée n'est refusée que si
        # aucune autre candidate de l'essai ne touchait son voisinage : sinon elle a pu être jugée sur un retrait
        # commun, et elle est réessayée sur la surface à jour. Un passage qui n'accepte rien est suivi d'un
        # passage de candidates éloignées les unes des autres (`_candidates_eloignees`), qui décide de chacune ;
        # une grappe refusée l'est pour de bon (`grappe_essayee`) : chaque passage avance, la boucle finit.
        reste_la = candidate[~np.isin(candidate, partants)]
        differees = np.zeros(len(reste_la), dtype=bool)
        if etage == "faces" and not seules:
            differees = _voisinage_partage(reste_la, candidate, soudees, gardees)
        refusees[reste_la[~differees]] = True
        gardees[partants] = False
        # Après un essai commun qui n'a rien retiré, les essais de faces éloignées se suivent jusqu'à ce que l'un
        # d'eux retire quelque chose ; chacun décide de toutes ses candidates, donc chacun avance.
        seules = etage == "faces" and not len(partants) and (seules or bool(differees.any()))
        reste_la = reste_la[~differees]
        plis["essayes"] += int(len(candidate))
        plis["retires"] += int(len(partants))
        plis["refuses"] += int(len(reste_la))
        plis["retires_par_grappes"] += int(len(partants)) if etage == "grappes" else 0
        plis["pixels_repris"] += int(gagnes[partants].sum())
        plis["pixels_qui_se_verraient"] += int(mauvais[reste_la].sum())
        plis["par_passage"].append([etage[0], int(len(candidate)), int(len(partants))])
        passes_plis += 1
    rapport["plis_vus"] = dict(plis, passes=passes_plis, retirer_les_plis_vus=bool(retirer_les_plis_vus))
    # 7. Les torsions qui restent sont coupées. Une seule arête variété parcourue dans le même sens par ses deux
    #    faces suffit à rendre non orientable toute la nappe qu'elle referme sur elle-même (définition du juge :
    #    les deux orientations d'une face se rejoignent) ; sur le rejeu du personnage (27/11/2026), 139 torsions
    #    vues tenaient ainsi 98 % de l'aire. Aucune orientation ne les défait : il faut couper. La moins vue des
    #    deux faces part (puis on recommence : un retrait peut rendre variété une arête qui portait trois faces).
    #    Sans torsion, toute nappe est orientable et l'orientation choisie est cohérente partout. Ce que la coupe
    #    peut montrer est borné par les pixels que gagnaient les faces coupées (`pixels_des_faces_coupees`).
    #    Sans contrôle des plis (panne du dessin), rien ne dit qu'une coupe ne se verrait pas : aucune face vue
    #    n'est coupée, les torsions restent et sont comptées.
    coupe: dict[str, Any] = {"faces": 0, "pixels_des_faces_coupees": 0, "passes": 0}
    couper = bool(couper_les_torsions_restantes)
    if couper and plis.get("panne"):
        couper = False
        coupe["motif"] = "contrôle des plis en panne : aucune torsion n'est coupée sans savoir si la coupe se voit"
    while couper:
        rang = np.flatnonzero(gardees)
        v = _voisines_par_arete(soudees[rang])
        tordue_ici = v["meme_sens"]
        if not tordue_ici.any():
            break
        a, b = rang[v["f1"][tordue_ici]], rang[v["f2"][tordue_ici]]
        partantes = np.unique(np.where(pixels[a] <= pixels[b], a, b))
        gardees[partantes] = False
        coupe["faces"] += int(len(partantes))
        coupe["pixels_des_faces_coupees"] += int(pixels[partantes].sum())
        coupe["passes"] += 1
    rapport["torsions_coupees"] = dict(coupe, couper_les_torsions_restantes=bool(couper_les_torsions_restantes))
    rang = np.flatnonzero(gardees)
    v = _voisines_par_arete(soudees[rang])
    reste = _nappes(len(rang), v["f1"], v["f2"], v["meme_sens"])["non_orientable"]
    rapport["torsions_restantes"] = _portrait_des_torsions(s, soudees, rang[v["f1"][v["meme_sens"]]],
                                                           rang[v["f2"][v["meme_sens"]]], e + r, aire)
    rapport.update({"retirer_les_torsions_cachees": bool(retirer_les_torsions_cachees),
                    "faces_cachees_retirees_sur_une_torsion": int((~gardees & ~vus).sum()),
                    "plis_vus_retires": int(plis["retires"]),
                    "part_aire_retiree": round(float(aire[~gardees].sum()) / aire_totale, 6),
                    "passes_de_retrait": passes, "torsions_visibles": torsions_visibles,
                    "paires_incoherentes_apres": int(v["meme_sens"].sum()),
                    "part_aire_non_orientable_apres": round(float(aire[rang][reste].sum()) / aire_totale, 6)})
    rapport.update({
        "nappes_non_orientables": int(len(np.unique(nappe[tordue]))),
        "part_aire_dans_une_nappe_non_orientable": round(float(aire[tordue].sum()) / aire_totale, 6),
        "faces_decidees_par_leur_vue_dans_la_torsion": decidees,
        "faces_qui_suivent_leurs_voisines": int(((etat != 0) & tordue).sum()) - decidees,
        "pas_de_propagation": int(pas),
        "faces_sans_decision": int((etat == 0).sum()),
        "retournees": int(retournees.sum()), "retourne": bool(retournees.any()),
        "part_aire_retournee": round(float(aire[retournees].sum()) / aire_totale, 6),
        "pixels_par_l_envers_apres": int(r.sum())})
    if not retournees.any() and gardees.all() and not reduite:
        restantes = int(v["meme_sens"].sum())
        rapport["motif"] = ("aucune paroi n'est vue davantage par son envers ni tordue : rien à changer" if not restantes
                            else "rien à retourner ni à retirer sans que cela se voie : %d torsion(s) restent" % restantes)
        rapport.update({"faces_confondues_apres": 0, "faces_d_aire_nulle_apres": 0,
                        "aretes_multiples_apres": int((v["compte"] > 2).sum())})
        rapport["duree_s"] = round(time.monotonic() - debut, 2)
        return tel_quel
    # Les pixels vus par l'envers APRÈS se remesurent sur la surface rendue : une coupe découvre ce qui était
    # derrière la face coupée, que les comptes d'avant ignorent.
    sortie = np.array(f)
    sortie[retournees] = sortie[retournees][:, [0, 2, 1]]
    sortie = sortie[gardees]
    occ_apres = None if occ is None else occ[gardees]
    # Ce que l'étape suivante pourrait encore réduire : faces confondues et faces d'aire nulle (zéro après la règle
    # 0), et les arêtes multiples qui restent (jonctions de faces distinctes, qu'aucune étape de l'export ne touche).
    conf_apres = _faces_confondues(soudees[gardees], aire[gardees], None if occ is None else occ[gardees])
    rapport.update({"faces_confondues_apres": int((conf_apres["taille"] > 1).sum()),
                    "faces_d_aire_nulle_apres": int(conf_apres["nulle"].sum()),
                    "aretes_multiples_apres": int((v["compte"] > 2).sum())})
    # Les masques rendus portent sur les faces REÇUES : une face confondue retirée par la règle 0 n'est pas gardée.
    retournees_entree = np.zeros(m_entree, dtype=bool)
    retournees_entree[entree] = retournees
    gardees_entree = np.zeros(m_entree, dtype=bool)
    gardees_entree[entree] = gardees
    retournees, gardees = retournees_entree, gardees_entree
    if sur_carte:
        import torch

        faces_apres = torch.from_numpy(sortie).to(device=faces.device, dtype=faces.dtype)
        remesure = cotes_vus(sommets, faces_apres, directions=directions, resolution=resolution,
                             dessiner_pixels=dessiner_pixels, occultantes=occ_apres)
        envers_apres = int(remesure["envers"].sum())
    else:
        remesure = cotes_vus(s, sortie, directions=directions, resolution=resolution,
                             dessiner_pixels=dessiner_pixels, occultantes=occ_apres)
        envers_apres = int(np.asarray(remesure["envers"]).sum())
    rapport["pixels_par_l_envers_apres"] = envers_apres
    rapport["duree_s"] = round(time.monotonic() - debut, 2)
    if sur_carte:
        import torch

        masque = torch.from_numpy(retournees).to(faces.device)
        garde = torch.from_numpy(gardees).to(faces.device)
        return {"faces": faces_apres.contiguous(), "retournees": masque, "gardees": garde, "rapport": rapport}
    return {"faces": sortie, "retournees": retournees, "gardees": gardees, "rapport": rapport}


# ------------------------------------------------------------------------------------------- dans l'export natif

# L'anneau du tri du décodé quand l'orientation d'après la vue encadre l'export. Mesuré le 27/11/2026 sur le rejeu
# du personnage (application/output/3d/juge/paroi/20261121/orientation/, comparaison_orientation.json) : avec
# l'orientation d'après la vue, l'anneau par arête variété laisse 4 à 5 fois moins d'auto-intersections dans une
# même coque (7 261 contre 29 196 à 37 777), 4 fois moins d'aire enfouie (0,021 contre 0,076 à 0,081) et 2,5
# fois moins de torsions (253 contre 625) que l'anneau par sommet, à intérieur visible égal (0,0001 à 0,0002).
# SANS cette orientation il est pire (intérieur visible 0,10 contre 0,011) : le tri par défaut reste par sommet.
ANNEAU_DU_DECODE_ORIENTE = "arête"


def trier_le_decode(sommets: Any, faces: Any, journal: list | None = None, anneau: str = "sommet") -> tuple[Any, Any]:
    """Le maillage décodé sans ses faces invisibles (branche de l'export sans remaillage). Mesuré le 21/11/2026 :
    le maillage décodé lui-même n'est vu qu'à 42 à 61 % de son aire. Une panne laisse le maillage tel quel et
    l'écrit au journal. `anneau` : voir `garder_le_visible` (par arête quand l'orientation d'après la vue suit,
    `ANNEAU_DU_DECODE_ORIENTE`)."""
    trace: dict[str, Any] = {"etape": "maillage décodé"}
    if journal is not None:
        journal.append(trace)
    try:
        if hasattr(sommets, "is_cuda") and not sommets.is_cuda:
            # L'export porte de toute façon le maillage sur la carte ; le dessin en a besoin dès maintenant.
            sommets, faces = sommets.cuda(), faces.cuda()
        tri = garder_le_visible(sommets, faces, anneau=anneau)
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


ETAPE_ORIENTATION = "orientation d'après la vue"
ETAPE_BOUCHAGE = "bouchage du visible"


def bouchage_du_visible(journal: list | None = None, module: Any = None):
    """Encadre `cumesh.CuMesh.fill_holes` le temps du bloc : le bouchage natif se fait, puis chaque bouchon
    (composante des faces ajoutées, liées par une arête) qu'aucune direction de vue ne montre est retiré. Un trou
    dont le bouchon ne se voit pas est caché par construction ; boucher ce qu'on ne voit pas ne fait que poser des
    parois dans la matière. Une panne laisse le bouchage natif et l'écrit au journal."""
    import contextlib

    @contextlib.contextmanager
    def bloc():
        cible = module
        if cible is None:
            import cumesh

            cible = cumesh.CuMesh
        origine = cible.fill_holes
        etat = _Remaillage(journal)

        def boucher(maillage: Any, *args: Any, **kwargs: Any) -> Any:
            avant = maillage.read()
            resultat = origine(maillage, *args, **kwargs)
            trace: dict[str, Any] = {"etape": ETAPE_BOUCHAGE}
            etat.journal.append(trace)
            try:
                trace.update(_retirer_les_bouchons_caches(maillage, *avant))
            except Exception as erreur:  # noqa: BLE001 - l'export continue sur le bouchage natif
                trace["panne"] = "%s: %s" % (type(erreur).__name__, erreur)
            return resultat

        cible.fill_holes = boucher
        try:
            yield etat
        finally:
            cible.fill_holes = origine

    return bloc()


def _retirer_les_bouchons_caches(maillage: Any, sommets_avant: Any, faces_avant: Any) -> dict[str, Any]:
    debut = time.monotonic()
    sommets, faces = maillage.read()
    sur_carte = hasattr(sommets, "is_cuda")
    sa = sommets_avant.cpu().numpy() if sur_carte else np.asarray(sommets_avant)
    s = sommets.cpu().numpy() if sur_carte else np.asarray(sommets)
    fa = faces_avant.long().cpu().numpy() if sur_carte else np.asarray(faces_avant, np.int64)
    f = faces.long().cpu().numpy() if sur_carte else np.asarray(faces, np.int64)
    if len(s) < len(sa) or not np.array_equal(s[:len(sa)], sa):
        return {"motif": "le bouchage a renuméroté les sommets : bouchons non identifiables, bouchage natif gardé"}
    n = np.int64(len(s) + 1)

    def cles(tri: np.ndarray) -> np.ndarray:
        t = np.sort(tri, axis=1)
        return (t[:, 0] * n + t[:, 1]) * n + t[:, 2]

    nouvelles = ~np.isin(cles(f), cles(fa))
    rapport: dict[str, Any] = {"faces_ajoutees": int(nouvelles.sum())}
    if not nouvelles.any():
        rapport["motif"] = "aucun trou bouché"
        return rapport
    vues = faces_vues(sommets, faces)["vues"]
    vues = vues.cpu().numpy() if sur_carte else np.asarray(vues)
    rang = np.flatnonzero(nouvelles)
    v = _voisines_par_arete(f[rang])
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components

    nombre, bouchon = connected_components(coo_matrix((np.ones(len(v["f1"]), np.int8), (v["f1"], v["f2"])),
                                                      shape=(len(rang), len(rang))), directed=False)
    bouchon_vu = np.bincount(bouchon, weights=vues[rang].astype(np.float64), minlength=nombre) > 0
    retirer = np.zeros(len(f), dtype=bool)
    retirer[rang[~bouchon_vu[bouchon]]] = True
    rapport.update({"bouchons": int(nombre), "bouchons_vus": int(bouchon_vu.sum()),
                    "faces_retirees": int(retirer.sum())})
    if retirer.any():
        # Le maillage est réinitialisé avec les faces gardées (comme le fait l'orientation d'après la vue) : un
        # retrait en place (`remove_faces`) laisse au CuMesh des tables d'adjacence périmées, et l'étape native
        # suivante (`remove_small_connected_components`) échoue alors sur la carte (mesuré le 27/11/2026,
        # « invalid configuration argument »).
        if sur_carte:
            import torch

            garde = torch.from_numpy(~retirer).to(faces.device)
            maillage.init(sommets.contiguous(), faces[garde].contiguous())
        else:
            maillage.init(sommets, np.asarray(faces)[~retirer])
        if hasattr(maillage, "remove_unreferenced_vertices"):
            maillage.remove_unreferenced_vertices()
    rapport["duree_s"] = round(time.monotonic() - debut, 2)
    return rapport


def orientation_par_la_vue(journal: list | None = None, module: Any = None, **reglages: Any):
    """Encadre `cumesh.CuMesh.unify_face_orientations` (ou la méthode de la classe `module`, pour les tests) le
    temps du bloc, comme `atlas_isotrope` encadre le dépliage : l'unification native se fait d'abord, puis chaque
    paroi est tournée vers l'extérieur d'après la vue (`orienter_par_la_vue`) et le maillage est réinitialisé avec
    les faces retournées. Une panne laisse l'orientation native et l'écrit au journal ; la méthode d'origine est
    rétablie à la sortie. `reglages` : options de `orienter_par_la_vue` (pour comparer les lois au rejeu)."""
    import contextlib

    @contextlib.contextmanager
    def bloc():
        cible = module
        if cible is None:
            import cumesh

            cible = cumesh.CuMesh
        origine = cible.unify_face_orientations
        etat = _Remaillage(journal)

        def unifier(maillage: Any, *args: Any, **kwargs: Any) -> Any:
            resultat = origine(maillage, *args, **kwargs)
            trace: dict[str, Any] = {"etape": ETAPE_ORIENTATION}
            etat.journal.append(trace)
            try:
                sommets, faces = maillage.read()
                try:
                    oriente = orienter_par_la_vue(sommets, faces, **reglages)
                except Exception as erreur:  # noqa: BLE001 - un second essai, plus léger, avant de renoncer
                    # Sans orientation, le décodé trié par arête est livré pire qu'avec le tri par sommet (mesuré
                    # le 27/11/2026, `ANNEAU_DU_DECODE_ORIENTE`) : avant de renoncer, un second essai libère la
                    # mémoire de la carte et dessine à la moitié du côté (le quart de la mémoire d'une image).
                    trace["repli"] = "%s: %s" % (type(erreur).__name__, erreur)
                    if hasattr(sommets, "is_cuda"):
                        import torch

                        torch.cuda.empty_cache()
                    plus_leger = dict(reglages)
                    plus_leger["resolution"] = max(1, int(reglages.get("resolution") or RESOLUTION) // 2)
                    oriente = orienter_par_la_vue(sommets, faces, **plus_leger)
                    trace["resolution_du_repli"] = plus_leger["resolution"]
                trace.update(oriente["rapport"])
                if oriente["retournees"] is not None:
                    garde = sommets.contiguous() if hasattr(sommets, "is_cuda") else sommets
                    maillage.init(garde, oriente["faces"])
                    if hasattr(maillage, "remove_unreferenced_vertices"):
                        maillage.remove_unreferenced_vertices()
            except Exception as erreur:  # noqa: BLE001 - l'export continue sur l'orientation native
                trace["panne"] = "%s: %s" % (type(erreur).__name__, erreur)
            return resultat

        cible.unify_face_orientations = unifier
        try:
            yield etat
        finally:
            cible.unify_face_orientations = origine

    return bloc()


def resume(journal: list) -> dict[str, Any] | None:
    """Ce que le dernier tri du journal a mesuré, en peu de champs, pour l'audit du pipeline ; et, sous
    « orientation », ce que la dernière orientation d'après la vue a fait."""
    traces = [t for t in journal or [] if isinstance(t, dict)]
    if not traces:
        return None
    tris = [t for t in traces if t.get("etape") not in (ETAPE_ORIENTATION, ETAPE_BOUCHAGE)]
    bouchages = [t for t in traces if t.get("etape") == ETAPE_BOUCHAGE]
    orientations = [t for t in traces if t.get("etape") == ETAPE_ORIENTATION]
    t = tris[-1] if tris else {}
    bilan = {"tris": len(tris), "etape": t.get("etape"), "faces": t.get("faces"),
             "part_des_faces_vues": t.get("part_des_faces_vues"), "faces_gardees": t.get("faces_gardees"),
             "anneau": t.get("anneau"), "retire": t.get("retire"), "motif": t.get("motif"), "panne": t.get("panne"),
             "duree_s": t.get("duree_s")}
    if orientations:
        o = orientations[-1]
        bilan["orientation"] = {k: o.get(k) for k in (
            "orientations", "faces", "retournees", "part_aire_retournee", "part_aire_dans_une_nappe_non_orientable",
            "faces_cachees_retirees_sur_une_torsion", "plis_vus_retires", "torsions_coupees", "part_aire_retiree",
            "torsions_visibles", "paires_incoherentes_apres",
            "part_aire_non_orientable_apres", "faces_confondues", "faces_confondues_apres", "faces_d_aire_nulle_apres",
            "aretes_multiples_apres", "pixels_par_l_envers_avant", "pixels_par_l_envers_apres", "pixels_vus",
            "motif", "panne", "duree_s")}
        bilan["orientation"]["orientations"] = len(orientations)
        bilan["orientation"]["repli"] = o.get("repli")
    # Le décodé trié par arête suppose l'orientation d'après la vue (`ANNEAU_DU_DECODE_ORIENTE`) : sans elle, la
    # livraison est pire qu'avec le tri par sommet (intérieur visible 0,10 contre 0,011, mesuré le 27/11/2026).
    if t.get("anneau") == "arête" and t.get("retire") and (not orientations or orientations[-1].get("panne")):
        bilan["avertissement"] = ("décodé trié par arête sans orientation d'après la vue réussie : surface livrée "
                                  "moins juste qu'avec le tri par sommet (intérieur visible mesuré 0,10 contre 0,011)")
    if bouchages:
        bilan["bouchage"] = {"bouchages": len(bouchages),
                             "bouchons": sum(int(t.get("bouchons") or 0) for t in bouchages),
                             "bouchons_vus": sum(int(t.get("bouchons_vus") or 0) for t in bouchages),
                             "faces_retirees": sum(int(t.get("faces_retirees") or 0) for t in bouchages),
                             "pannes": [t["panne"] for t in bouchages if t.get("panne")] or None}
    return bilan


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


# Points tirés sur la surface (au prorata de l'aire) pour la part enfouie. Le juge en tire 32 768 sur processeur
# (`juge_3d.impression.POINTS_DE_PAROI`) ; huit fois plus sur la carte coûte moins d'une seconde et rend l'écart
# d'une étape à l'autre lisible au millième (écart type d'une proportion de 0,05 : 0,0004).
POINTS_ENFOUIS = 262_144
# Départ d'un rayon, en fraction de la taille. Le juge part à 1e-6 en double précision ; la carte calcule en
# simple précision (7 chiffres, soit 6e-8 sur des coordonnées d'ordre 0,5) : 1e-5 laisse 150 pas d'arrondi entre
# la face de départ et le point d'où part le rayon, et reste 65 fois sous la taille d'un voxel du décodage (1/1536).
DEPART_RAYON_CARTE = 1e-5


def _topologie_du_juge(sommets: np.ndarray, faces: np.ndarray) -> dict[str, Any]:
    """Étanchéité telle que `juge_3d.impression` la mesure sur un fichier : sommets confondus soudés, puis arêtes,
    nappes et éventails (même code que le juge, pour que la mesure de chaque étape soit celle du fichier livré)."""
    from juge_3d import impression
    from juge_3d import maillage as lecture

    utiles, local = np.unique(faces, return_inverse=True)
    employe = lecture.Maillage(np.asarray(sommets, np.float64)[utiles], local.reshape(-1, 3).astype(np.int64),
                               np.zeros(len(faces), np.int64))
    soude = lecture.souder(employe)
    utiles, local = np.unique(soude.faces, return_inverse=True)
    f = local.reshape(-1, 3).astype(np.int64)
    s = soude.sommets[utiles]
    aires = lecture.aires(lecture.Maillage(s, f, np.zeros(len(f), np.int64)))
    topo = impression._topologie(f, len(s), aires)
    total = float(aires.sum()) or 1.0
    return {"aretes_libres": int((topo["compte"] == 1).sum()), "aretes_multiples": int((topo["compte"] > 2).sum()),
            "sommets_non_varietes": int((topo["eventails"] > 1).sum()), "faces_en_double": int(topo["faces_en_double"]),
            "paires_voisines_incoherentes": int(topo["paires_incoherentes"]), "coques": int(topo["nombre_coques"]),
            "part_aire_non_orientable": round(float(aires[topo["non_orientable"]].sum()) / total, 6),
            "part_aire_a_retourner": round(float(topo["aire_a_retourner"]) / total, 6)}


def _copies_et_aires_nulles(sommets: np.ndarray, faces: np.ndarray) -> dict[str, int]:
    """Ce qu'une étape qui ne garde qu'une face par triangle, ou qui retire les faces d'aire nulle, changerait :
    faces dans un groupe de faces confondues (positions soudées à `TOLERANCE_DE_SOUDURE`, comme la loi les soude),
    groupes d'enroulements contraires, faces d'aire nulle (ou dont deux sommets se soudent)."""
    s = np.asarray(sommets, np.float64)
    f = np.asarray(faces, np.int64)
    t = s[f]
    aire = 0.5 * np.linalg.norm(np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]), axis=1)
    conf = _faces_confondues(_souder_par_position(s, f), aire)
    copie = conf["taille"] > 1
    contraires = 0
    if copie.any():
        g, sens = conf["groupe"][copie], conf["sens"][copie]
        net = np.bincount(g, weights=sens)
        nombre = np.bincount(g)
        presents = nombre > 0
        contraires = int((np.abs(net[presents]) < nombre[presents]).sum())
    return {"faces_confondues": int(copie.sum()), "groupes_confondus": int(len(np.unique(conf["groupe"][copie]))),
            "groupes_confondus_d_enroulements_contraires": contraires, "faces_d_aire_nulle": int(conf["nulle"].sum())}


def _temoin_de_torsion(faces: np.ndarray, f1: np.ndarray, f2: np.ndarray, meme_sens: np.ndarray,
                       dans: np.ndarray) -> dict[str, Any] | None:
    """Une boucle de faces voisines (par des arêtes variétés) qui revient sur sa face de départ retournée : la
    preuve, indépendante du revêtement double du juge, qu'une nappe n'est pas orientable. Parcours en largeur
    depuis une face de la nappe `dans` ; la parité de chaque face dit si elle est retournée par rapport à la
    racine ; une arête dont la parité contredit sa relation ferme une boucle dont le nombre d'arêtes parcourues
    dans le même sens est impair."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import breadth_first_order

    lien = dans[f1] & dans[f2]
    a, b, ms = f1[lien], f2[lien], meme_sens[lien]
    if not len(a):
        return None
    m = len(faces)
    graphe = coo_matrix((np.ones(len(a), np.int8), (a, b)), shape=(m, m)).tocsr()
    racine = int(a[0])
    ordre, pred = breadth_first_order(graphe, racine, directed=False, return_predecessors=True)
    relation: dict[tuple[int, int], int] = {}
    for x, y, z in zip(a.tolist(), b.tolist(), ms.tolist()):
        relation[(x, y)] = relation[(y, x)] = int(z)
    parite = np.zeros(m, dtype=np.int64)
    for noeud in ordre[1:].tolist():
        p = int(pred[noeud])
        parite[noeud] = parite[p] ^ relation[(p, noeud)]
    atteint = np.zeros(m, dtype=bool)
    atteint[ordre] = True
    conflit = atteint[a] & atteint[b] & ((parite[a] ^ parite[b]) != ms.astype(np.int64))
    if not conflit.any():
        return {"aretes_en_conflit": 0}
    i = int(np.flatnonzero(conflit)[0])
    x, y = int(a[i]), int(b[i])

    def chemin(n: int) -> list[int]:
        suite = [n]
        while suite[-1] != racine:
            suite.append(int(pred[suite[-1]]))
        return suite

    cx, cy = chemin(x), chemin(y)
    communs = set(cx) & set(cy)
    cx = cx[:next(k for k, n in enumerate(cx) if n in communs) + 1]
    cy = cy[:next(k for k, n in enumerate(cy) if n in communs) + 1]
    boucle = cx + cy[-2::-1]
    meme = sum(relation[(boucle[k], boucle[k + 1])] for k in range(len(boucle) - 1)) + relation[(y, x)]
    return {"aretes_en_conflit": int(conflit.sum()), "faces_de_la_boucle": len(boucle),
            "aretes_de_meme_sens_sur_la_boucle": int(meme), "boucle_qui_retourne": bool(meme % 2 == 1),
            "arete_fermante": [x, y]}


def diagnostiquer_l_orientation(fichier: str) -> dict[str, Any]:
    """Où sont, dans un fichier livré, les paires de faces voisines d'orientations contraires, et pourquoi le juge
    le dit non orientable (sur processeur).

    Le fichier est soudé comme `juge_3d.impression` le soude (tolérance relative à la diagonale) ET par position
    exacte, pour dire si les deux soudures concordent. Pour chaque paire incohérente : son arête est-elle une
    couture du fichier (ses deux extrémités y sont dédoublées), ses faces touchent-elles une arête multiple, un bord
    libre, une face confondue. Pour la plus grande nappe non orientable : une boucle témoin (`_temoin_de_torsion`)."""
    from juge_3d import impression
    from juge_3d import maillage as lecture

    brut = lecture.lire(fichier)
    utiles, local = np.unique(brut.faces, return_inverse=True)
    employe = lecture.Maillage(brut.sommets[utiles], local.reshape(-1, 3).astype(np.int64),
                               np.zeros(len(brut.faces), np.int64))
    soude = lecture.souder(employe)
    garde, local = np.unique(soude.faces, return_inverse=True)
    f = local.reshape(-1, 3).astype(np.int64)
    s = soude.sommets[garde]
    # Multiplicité de chaque sommet soudé dans le fichier : plus d'un sommet du fichier = une couture.
    vers = np.searchsorted(garde, soude.soudure)
    dedans = (vers < len(garde)) & (garde[np.minimum(vers, len(garde) - 1)] == soude.soudure)
    multiplicite = np.bincount(vers[dedans], minlength=len(garde))
    aires = lecture.aires(lecture.Maillage(s, f, np.zeros(len(f), np.int64)))
    topo = impression._topologie(f, len(s), aires)
    exacte = _souder_par_position(employe.sommets, employe.faces, tolerance_relative=0.0)
    exacte = exacte[(exacte[:, 0] != exacte[:, 1]) & (exacte[:, 1] != exacte[:, 2]) & (exacte[:, 0] != exacte[:, 2])]
    v_exacte = _voisines_par_arete(exacte)
    v = _voisines_par_arete(f)
    inc = v["meme_sens"]
    a, b = v["f1"][inc], v["f2"][inc]
    compte = topo["compte"][topo["arete_he"]].reshape(-1, 3)
    touche_multiple = (compte > 2).any(axis=1)
    touche_libre = (compte == 1).any(axis=1)
    conf = _faces_confondues(f, aires)
    confondue = conf["taille"] > 1
    communes = np.array([np.intersect1d(f[x], f[y]) for x, y in zip(a, b)]).reshape(-1, 2) if len(a) else np.zeros(
        (0, 2), np.int64)
    couture = (multiplicite[communes] > 1).all(axis=1) if len(a) else np.zeros(0, bool)
    t = s[f]
    n = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
    n /= np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-30)
    cos = (n[a] * n[b]).sum(axis=1)
    mediane = float(np.median(aires)) or 1.0
    total = float(aires.sum()) or 1.0
    rapport: dict[str, Any] = {
        "schema": SCHEMA, "fichier": str(fichier), "faces": int(len(f)), "sommets_fichier": int(len(brut.sommets)),
        "sommets_soudes": int(len(s)),
        "soudure_exacte_concorde_avec_celle_du_juge": bool(
            len(exacte) == len(f) and int(v_exacte["meme_sens"].sum()) == int(inc.sum())),
        "paires_incoherentes": int(inc.sum()),
        "aretes_multiples": int((topo["compte"] > 2).sum()), "aretes_libres": int((topo["compte"] == 1).sum()),
        "faces_en_double": int(topo["faces_en_double"]),
        "part_aire_non_orientable": round(float(aires[topo["non_orientable"]].sum()) / total, 6),
        **{k: w for k, w in _copies_et_aires_nulles(s, f).items()},
        "paires": {"arete_sur_une_couture_du_fichier": int(couture.sum()),
                   "touchent_une_arete_multiple": int((touche_multiple[a] | touche_multiple[b]).sum()),
                   "touchent_un_bord_libre": int((touche_libre[a] | touche_libre[b]).sum()),
                   "touchent_une_face_confondue": int((confondue[a] | confondue[b]).sum()),
                   "cos_entre_normales": ({"p10": round(float(np.quantile(cos, 0.1)), 3),
                                           "mediane": round(float(np.median(cos)), 3),
                                           "p90": round(float(np.quantile(cos, 0.9)), 3)} if len(a) else None),
                   "aire_de_la_plus_petite_sur_la_mediane": (round(float(np.median(
                       np.minimum(aires[a], aires[b]) / mediane)), 4) if len(a) else None),
                   "centres": (0.5 * (t[a].mean(axis=1) + t[b].mean(axis=1))).round(5).tolist()[:64]}}
    nappes = _nappes(len(f), v["f1"], v["f2"], v["meme_sens"])
    non_or = nappes["non_orientable"]
    if non_or.any():
        # La plus grande nappe non orientable (même définition que le juge : revêtement double par arêtes variétés).
        principale = int(np.bincount(nappes["nappe"][non_or], weights=aires[non_or]).argmax())
        dans = non_or & (nappes["nappe"] == principale)
        rapport["part_aire_de_la_plus_grande_nappe_non_orientable"] = round(float(aires[dans].sum()) / total, 6)
        temoin = _temoin_de_torsion(f, v["f1"], v["f2"], v["meme_sens"], dans)
        if temoin and temoin.get("arete_fermante"):
            x, y = temoin["arete_fermante"]
            temoin["centre_de_l_arete_fermante"] = (0.5 * (t[x].mean(axis=0) + t[y].mean(axis=0))).round(5).tolist()
            temoin["arete_fermante_sur_une_couture"] = bool(
                (multiplicite[np.intersect1d(f[x], f[y])] > 1).all())
        rapport["torsion"] = temoin
    return rapport


def _bords_libres(sommets: np.ndarray, faces: np.ndarray, voisines: int = 32) -> dict[str, Any]:
    """Ce que sont les arêtes libres (une seule face) d'un maillage soudé : leurs boucles, et pour chacune la
    distance de son milieu à la plus proche surface qui n'est pas son propre voisinage (faces qui ne touchent ni ses
    extrémités ni leurs voisins immédiats), en longueurs d'arête médianes. Une fissure de largeur nulle (deux lèvres
    au même endroit) ou un bord posé sur une surface qui le recouvre sont à ~0 ; un vrai trou ouvert est loin de
    tout. C'est ce qui dit si l'on peut recoudre (fermeture éclair sur la surface voisine) ou s'il faut boucher."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    from scipy.spatial import cKDTree
    import trimesh

    s = np.asarray(sommets, np.float64)
    f = np.asarray(faces, np.int64)
    n = len(s)
    he = np.concatenate([f[:, [0, 1]], f[:, [1, 2]], f[:, [2, 0]]])
    cle = np.sort(he, axis=1)
    cles, compte = np.unique(cle[:, 0] * n + cle[:, 1], return_counts=True)
    libres = cles[compte == 1]
    longueurs = np.linalg.norm(s[cles // n] - s[cles % n], axis=1)
    mediane = float(np.median(longueurs)) if len(longueurs) else 0.0
    rapport: dict[str, Any] = {"aretes_libres": int(len(libres)), "longueur_d_arete_mediane": round(mediane, 7)}
    if not len(libres) or mediane <= 0:
        return rapport
    u, w = libres // n, libres % n
    graphe = coo_matrix((np.ones(len(u)), (u, w)), shape=(n, n))
    _, etiquette = connected_components(graphe, directed=False)
    boucle = etiquette[u]
    _, par_boucle = np.unique(boucle, return_counts=True)
    rapport["boucles"] = int(len(par_boucle))
    rapport["aretes_par_boucle"] = {"mediane": float(np.median(par_boucle)), "max": int(par_boucle.max()),
                                    "boucles_de_3_aretes_ou_moins": int((par_boucle <= 3).sum())}
    milieux = 0.5 * (s[u] + s[w])
    centres = s[f].mean(axis=1)
    k = int(min(voisines, len(f)))
    _, candidates = cKDTree(centres).query(milieux, k=k)
    candidates = np.asarray(candidates).reshape(len(u), k)
    # Voisinage exclu : les extrémités et leurs voisins immédiats (un sommet relié à l'une d'elles par une arête).
    def relie(x: np.ndarray, y: np.ndarray) -> np.ndarray:
        a_, b_ = np.minimum(x, y), np.maximum(x, y)
        return np.isin(a_ * n + b_, cles) | (x == y)

    proche = np.full(len(u), np.inf)
    for j in range(k):
        c = candidates[:, j]
        sommets_c = f[c]
        exclue = np.zeros(len(u), bool)
        for col in range(3):
            x = sommets_c[:, col]
            exclue |= relie(x, u) | relie(x, w)
        garde = ~exclue
        if garde.any():
            point = trimesh.triangles.closest_point(s[f[c[garde]]], milieux[garde])
            d = np.linalg.norm(point - milieux[garde], axis=1)
            proche[garde] = np.minimum(proche[garde], d)
    relatif = proche / mediane
    rapport["distance_a_la_surface_voisine_en_aretes"] = {
        "part_a_moins_de_0_1": round(float((relatif <= 0.1).mean()), 4),
        "part_a_moins_de_0_5": round(float((relatif <= 0.5).mean()), 4),
        "part_a_moins_de_2": round(float((relatif <= 2.0).mean()), 4),
        "part_sans_surface_dans_les_%d_plus_proches" % k: round(float(np.isinf(relatif).mean()), 4),
        "mediane": (round(float(np.median(relatif[np.isfinite(relatif)])), 4) if np.isfinite(relatif).any() else None)}
    return rapport


def mesurer_les_bords_libres(fichier: str) -> dict[str, Any]:
    """`_bords_libres` sur un fichier livré, soudé comme `juge_3d.impression` le soude (sur processeur)."""
    from juge_3d import maillage as lecture

    brut = lecture.lire(fichier)
    soude = lecture.souder(brut)
    garde, local = np.unique(soude.faces, return_inverse=True)
    f = local.reshape(-1, 3).astype(np.int64)
    f = f[(f[:, 0] != f[:, 1]) & (f[:, 1] != f[:, 2]) & (f[:, 0] != f[:, 2])]
    return {"fichier": str(fichier), **_bords_libres(soude.sommets[garde], f)}


def rejouer_l_aval_sur_processeur(fichier: str, *, remaillage: bool = False, orienter: bool = False,
                                  directions_simulees: int = 26) -> dict[str, Any]:
    """Rejoue, sur processeur, ce que l'export fait de la surface APRÈS l'orientation, et mesure à chaque étape
    l'étanchéité du juge (`_topologie_du_juge`) et ce qu'une étape suivante pourrait encore réduire
    (`_copies_et_aires_nulles`).

    `fichier` : la surface telle que l'orientation la rend (le `.ply` d'un rejeu, repère du fichier livré). Les
    étapes sont celles de l'export natif et du générateur, dans leur ordre :
    1. dépliage UV : faces dégénérées retirées (`CuMesh.remove_degenerate_faces`, seuils par défaut : aire ≤ 1e-24
       et aire ≤ 1e-12 × plus grande arête²), puis sommets dédoublés le long des coutures. Les coutures du vrai
       dépliage demandent la carte ; elles sont encadrées par deux bornes : aucune couture, et toutes les arêtes en
       couture (chaque face ses trois sommets) ;
    2. `hygiene_topologique_glb_mesh` du générateur ;
    3. avec `remaillage` : `_lisser_geometrie_post_remesh` (réglages du générateur) puis la seconde hygiène.
    Avec `orienter`, la règle 0 et les nappes de `orienter_par_la_vue` sont d'abord rejouées sur la surface, avec
    une vue SIMULÉE sans occultation (chaque face tournée vers le regard gagne un pixel) : la topologie rendue est
    celle de la loi, ses choix d'orientation ne sont pas ceux de la vraie vue. Les plis vus ne sont pas rejoués
    (ils demandent le dessin des images)."""
    import trimesh

    from aurora_hunyuan.aurora_trellis_wrapper import _lisser_geometrie_post_remesh, hygiene_topologique_glb_mesh

    debut = time.monotonic()
    lu = trimesh.load(fichier, process=False, force="mesh")
    s0 = np.asarray(lu.vertices, np.float64)
    f0 = np.asarray(lu.faces, np.int64)
    rapport: dict[str, Any] = {"schema": SCHEMA, "fichier": str(fichier), "remaillage": bool(remaillage),
                               "orienter": bool(orienter), "bornes": {}}

    def mesure(etape: str, s: np.ndarray, f: np.ndarray) -> dict[str, Any]:
        return {"etape": etape, "faces": int(len(f)), **_topologie_du_juge(s, f), **_copies_et_aires_nulles(s, f)}

    etapes_communes = [mesure("sortie de l'orientation", s0, f0)]
    if orienter:
        def dessin_sans_occultation(sommets, faces, direction, centre, rayon, resolution):
            t = sommets[faces]
            n = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
            return np.flatnonzero(n @ direction < 0)

        o = orienter_par_la_vue(s0, f0, directions=directions_simulees, resolution=1,
                                dessiner_pixels=dessin_sans_occultation, retirer_les_plis_vus=False)
        rapport["orientation_simulee"] = {k: o["rapport"].get(k) for k in (
            "faces_confondues", "retournees", "faces_cachees_retirees_sur_une_torsion", "torsions_coupees",
            "paires_incoherentes_apres", "part_aire_non_orientable_apres", "faces_confondues_apres",
            "faces_d_aire_nulle_apres", "aretes_multiples_apres", "duree_s")}
        f0 = np.asarray(o["faces"], np.int64)
        etapes_communes.append(mesure("règle 0 et nappes (vue simulée sans occultation)", s0, f0))
    t = s0[f0]
    aire = 0.5 * np.linalg.norm(np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]), axis=1)
    plus_grande = np.max(np.stack([np.sum((t[:, k] - t[:, (k + 1) % 3]) ** 2, axis=1) for k in range(3)]), axis=0)
    degeneree = (aire <= 1e-24) & (aire <= 1e-12 * plus_grande)
    f1 = f0[~degeneree]
    etapes_communes.append(dict(mesure("dépliage : faces dégénérées retirées", s0, f1),
                                faces_degenerees_retirees=int(degeneree.sum())))
    rapport["etapes_communes"] = etapes_communes
    for borne in ("aucune couture", "toutes les arêtes en couture"):
        if borne == "aucune couture":
            s, f = s0, f1
        else:
            s, f = s0[f1].reshape(-1, 3), np.arange(3 * len(f1), dtype=np.int64).reshape(-1, 3)
        m = trimesh.Trimesh(s, f, process=False)
        lignes = [mesure("dépliage : " + borne, s, f)]
        r = hygiene_topologique_glb_mesh(m)
        lignes.append(dict(mesure("hygiène topologique", np.asarray(m.vertices, np.float64),
                                  np.asarray(m.faces, np.int64)), rapport_de_l_etape=r))
        if remaillage:
            _lisser_geometrie_post_remesh(m, smooth_iters=45, max_delta=0.0045, crease_deg=35.0)
            lignes.append(mesure("lissage après remaillage", np.asarray(m.vertices, np.float64),
                                 np.asarray(m.faces, np.int64)))
            r = hygiene_topologique_glb_mesh(m)
            lignes.append(dict(mesure("hygiène topologique (2)", np.asarray(m.vertices, np.float64),
                                      np.asarray(m.faces, np.int64)), rapport_de_l_etape=r))
        rapport["bornes"][borne] = lignes
    rapport["duree_s"] = round(time.monotonic() - debut, 1)
    return rapport


def mesurer_l_orientation(sommets: Any, faces: Any, *, directions: int | None = None, resolution: int | None = None,
                          points: int = POINTS_ENFOUIS, topologie: bool = True) -> dict[str, Any]:
    """Ce qui dit si une surface est tournée vers l'extérieur (tenseurs sur la carte) :

    - part de l'aire vue qui n'est vue QUE par son envers (une paroi retournée, ou l'intérieur d'une couche) ;
    - part des pixels où la face gagnante montre son envers ;
    - part de l'aire ENFOUIE : un rayon qui part d'un point de la surface le long de sa normale ressort d'une paroi
      par son envers, donc le point est dans la matière (définition de `juge_3d.impression`) ;
    - l'étanchéité du juge (arêtes multiples, paires incohérentes, aire non orientable), sur processeur.
    """
    import cumesh
    import torch

    s = sommets.float().contiguous()
    f = faces.int().contiguous()
    t = s[f.long()]
    n = torch.linalg.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
    aire = 0.5 * n.norm(dim=1)
    unitaire = n / aire.clamp_min(1e-30).unsqueeze(1) * 0.5
    cotes = cotes_vus(s, f, directions=directions, resolution=resolution)
    e, r = cotes["endroit"], cotes["envers"]
    vue = (e + r) > 0
    aire_totale = float(aire.sum())
    aire_vue = float(aire[vue].sum()) or 1.0
    rapport: dict[str, Any] = {
        "faces": int(f.shape[0]), "aire": round(aire_totale, 5),
        "part_des_faces_vues": round(float(vue.float().mean()), 6),
        "part_aire_vue": round(aire_vue / aire_totale, 6),
        "part_aire_vue_par_l_envers_seul": round(float(aire[(r > 0) & (e == 0)].sum()) / aire_vue, 6),
        "part_aire_vue_surtout_par_l_envers": round(float(aire[r > e].sum()) / aire_vue, 6),
        "part_des_pixels_par_l_envers": round(float(r.sum()) / max(float((e + r).sum()), 1.0), 6)}
    # Part enfouie : points tirés au prorata de l'aire, rayon le long de la normale.
    generateur = torch.Generator(device=s.device).manual_seed(0)
    cumul = torch.cumsum(aire.double(), dim=0)
    tirage = (torch.arange(points, device=s.device, dtype=torch.float64) + 0.5) / points * cumul[-1]
    face = torch.searchsorted(cumul, tirage).clamp_max(f.shape[0] - 1)
    u = torch.rand(points, device=s.device, generator=generateur)
    v = torch.rand(points, device=s.device, generator=generateur)
    dehors = u + v > 1
    u, v = torch.where(dehors, 1 - u, u), torch.where(dehors, 1 - v, v)
    tf = t[face]
    point = tf[:, 0] + u.unsqueeze(1) * (tf[:, 1] - tf[:, 0]) + v.unsqueeze(1) * (tf[:, 2] - tf[:, 0])
    taille = float((s.max(dim=0).values - s.min(dim=0).values).max())
    direction = unitaire[face]
    bvh = cumesh.cuBVH(s, f)
    _, touchee, _ = bvh.ray_trace(point + DEPART_RAYON_CARTE * taille * direction, direction)
    cote = (unitaire[touchee.clamp_min(0)] * direction).sum(dim=1)
    rapport["part_aire_enfouie"] = round(float(((touchee >= 0) & (cote > 0)).float().mean()), 6)
    del bvh, t, tf
    if topologie:
        rapport.update(_topologie_du_juge(s.double().cpu().numpy(), f.long().cpu().numpy()))
    return rapport


def _rotation_gltf(sommets: np.ndarray) -> np.ndarray:
    """Le repère du fichier livré : l'export natif écrit (x, z, −y) (`o_voxel.postprocess.to_glb`)."""
    p = np.array(sommets, dtype=np.float64)
    return np.column_stack([p[:, 0], p[:, 2], -p[:, 1]])


def rejouer_l_export_sans_remaillage(decode: str, sortie: str, nom: str, *, tri: str | None = None,
                                     orientation: str = "native", bouchage: str = "natif",
                                     faces_cible: int = 650_000, mesurer_chaque_etape: bool = True,
                                     juger: bool = True, reglages_orientation: dict | None = None,
                                     remaillage: bool = False, resolution_remaillage: int = 768,
                                     recollage: float = 0.94, aval: bool = False) -> dict[str, Any]:
    """Rejoue, hors du générateur, la chaîne géométrique de l'export SANS remaillage
    (`o_voxel.postprocess.to_glb`, branche `remesh=False`) sur un maillage décodé gardé, et mesure après CHAQUE
    étape ce qui dit l'orientation (`mesurer_l_orientation`). Avec `remaillage`, c'est la branche `remesh=True`
    (remaillage par bande, trié par `remaillage_sans_l_invisible` si `tri` est donné) qui est rejouée.

    `tri` : None (aucun), ou l'anneau du tri du décodé (« sommet », « arête »). `orientation` : « native »
    (`unify_face_orientations` seul) ou « vue » (encadrement `orientation_par_la_vue`). `bouchage` : « natif » ou
    « visible » (encadrement `bouchage_du_visible`). Écrit `<nom>.ply` (repère du fichier livré),
    `<nom>.rejeu.json` et, si `juger`, les mesures `juge_3d.solidite` et `juge_3d.impression` du résultat.
    Avec `aval`, la suite de l'export après l'orientation est rejouée aussi (dépliage UV, hygiène topologique du
    générateur, lissage si remaillage), mesurée étape par étape comme le fichier livré, et écrite dans
    `<nom>_aval.ply` (c'est elle qui dit quelle étape fait renaître des paires incohérentes).
    Demande la carte graphique.
    """
    import contextlib
    import json
    from pathlib import Path

    import cumesh
    import torch
    import trimesh

    debut = time.monotonic()
    dossier = Path(sortie)
    dossier.mkdir(parents=True, exist_ok=True)
    torch.cuda.reset_peak_memory_stats()
    libre_au_depart = torch.cuda.mem_get_info()[0]
    libre_minimal = [libre_au_depart]
    lu = np.load(decode)
    v = torch.from_numpy(lu["vertices"]).float().cuda()
    f = torch.from_numpy(lu["faces"].astype(np.int32)).cuda()
    journal: list = []
    rapport: dict[str, Any] = {"schema": SCHEMA, "decode": str(decode), "nom": nom, "tri": tri,
                               "remaillage": bool(remaillage),
                               "orientation": orientation, "reglages_orientation": reglages_orientation,
                               "bouchage": bouchage, "faces_cible": faces_cible,
                               "etapes": []}

    def noter(etape: str, points: Any, triangles: Any, duree: float, mesurer: bool = True) -> None:
        libre_minimal[0] = min(libre_minimal[0], torch.cuda.mem_get_info()[0])
        ligne: dict[str, Any] = {"etape": etape, "duree_s": round(duree, 2), "faces": int(triangles.shape[0])}
        if mesurer:
            ligne.update(mesurer_l_orientation(points, triangles))
        rapport["etapes"].append(ligne)
        print(json.dumps(ligne, ensure_ascii=False), flush=True)

    noter("maillage décodé", v, f, 0.0, mesurer_chaque_etape)
    if tri is not None and not remaillage:
        t0 = time.monotonic()
        tri_r = garder_le_visible(v, f, anneau=tri)
        rapport["rapport_du_tri"] = tri_r["rapport"]
        v, f = tri_r["sommets"].contiguous(), tri_r["faces"].int().contiguous()
        torch.cuda.synchronize()
        noter("tri du décodé (anneau par %s)" % tri, v, f, time.monotonic() - t0, mesurer_chaque_etape)

    pile = contextlib.ExitStack()
    if orientation == "vue":
        pile.enter_context(orientation_par_la_vue(journal, **(reglages_orientation or {})))
    if bouchage == "visible":
        pile.enter_context(bouchage_du_visible(journal))
    if remaillage and tri is not None:
        pile.enter_context(remaillage_sans_l_invisible(journal))
    with pile:
        m = cumesh.CuMesh()
        m.init(v, f)

        def remailler() -> None:
            # Branche `remesh=True` de `o_voxel.postprocess.to_glb`, à la résolution que le générateur débloque
            # (`AURORA_TRELLIS2_REMESH_RES`, 768 par défaut) et au recollage qu'il emploie (0,94).
            points, triangles = m.read()
            bvh = cumesh.cuBVH(points, triangles)
            m.init(*cumesh.remeshing.remesh_narrow_band_dc(
                points, triangles, center=torch.zeros(3, device="cuda"),
                scale=(resolution_remaillage + 3.0) / resolution_remaillage, resolution=resolution_remaillage,
                band=1, project_back=recollage, verbose=False, bvh=bvh))

        if remaillage:
            chaine = [("bouchage initial", lambda: m.fill_holes(max_hole_perimeter=2.5)),
                      ("remaillage par bande" + (" trié" if tri is not None else ""), remailler),
                      ("simplification à la cible", lambda: m.simplify(faces_cible, verbose=False)),
                      ("faces en double retirées", m.remove_duplicate_faces),
                      ("arêtes non variétés réparées", m.repair_non_manifold_edges),
                      ("petits morceaux retirés", lambda: m.remove_small_connected_components(1e-4)),
                      ("bouchage", lambda: m.fill_holes(max_hole_perimeter=2.5)),
                      ("orientation unifiée", m.unify_face_orientations)]
        else:
            chaine = [("bouchage initial", lambda: m.fill_holes(max_hole_perimeter=2.5)),
                      ("simplification à 3 × la cible", lambda: m.simplify(faces_cible * 3, verbose=False)),
                      ("faces en double retirées", m.remove_duplicate_faces),
                      ("arêtes non variétés réparées", m.repair_non_manifold_edges),
                      ("petits morceaux retirés", lambda: m.remove_small_connected_components(1e-4)),
                      ("bouchage", lambda: m.fill_holes(max_hole_perimeter=2.5)),
                      ("simplification à la cible", lambda: m.simplify(faces_cible, verbose=False)),
                      ("faces en double retirées (2)", m.remove_duplicate_faces),
                      ("arêtes non variétés réparées (2)", m.repair_non_manifold_edges),
                      ("petits morceaux retirés (2)", lambda: m.remove_small_connected_components(1e-4)),
                      ("bouchage (2)", lambda: m.fill_holes(max_hole_perimeter=2.5)),
                      ("orientation unifiée", m.unify_face_orientations)]
        for rang, (etape, action) in enumerate(chaine):
            t0 = time.monotonic()
            action()
            torch.cuda.synchronize()
            points, triangles = m.read()
            noter(etape, points, triangles, time.monotonic() - t0, mesurer_chaque_etape or rang == len(chaine) - 1)
        points, triangles = m.read()
        if aval:
            # Ce que l'export et le générateur font ensuite de la surface orientée, dans leur ordre : dépliage UV
            # (faces dégénérées retirées, sommets dédoublés aux coutures ; découpage du générateur par défaut),
            # passage au repère du fichier, hygiène topologique, et, avec remaillage, lissage puis seconde hygiène.
            # Chaque étape est mesurée comme le fichier livré (`_topologie_du_juge`).
            import math

            from aurora_hunyuan.aurora_trellis_wrapper import (_lisser_geometrie_post_remesh,
                                                               hygiene_topologique_glb_mesh)

            def noter_aval(etape: str, s_np: np.ndarray, f_np: np.ndarray, duree: float, **plus: Any) -> None:
                ligne = {"etape": etape, "duree_s": round(duree, 2), "faces": int(len(f_np)),
                         **_topologie_du_juge(s_np, f_np), **_copies_et_aires_nulles(s_np, f_np), **plus}
                rapport["etapes"].append(ligne)
                print(json.dumps(ligne, ensure_ascii=False), flush=True)

            t0 = time.monotonic()
            s_uv, f_uv, _, _ = m.uv_unwrap(compute_charts_kwargs={
                "threshold_cone_half_angle_rad": math.radians(90.0), "refine_iterations": 0, "global_iterations": 1,
                "smooth_strength": 1.0}, return_vmaps=True, verbose=False)
            maillage_livre = trimesh.Trimesh(_rotation_gltf(s_uv.cpu().numpy()), f_uv.cpu().numpy().astype(np.int64),
                                             process=False)
            noter_aval("dépliage UV", np.asarray(maillage_livre.vertices), np.asarray(maillage_livre.faces),
                       time.monotonic() - t0)
            t0 = time.monotonic()
            r_h = hygiene_topologique_glb_mesh(maillage_livre)
            noter_aval("hygiène topologique", np.asarray(maillage_livre.vertices), np.asarray(maillage_livre.faces),
                       time.monotonic() - t0, rapport_de_l_etape=r_h)
            if remaillage:
                t0 = time.monotonic()
                _lisser_geometrie_post_remesh(maillage_livre, smooth_iters=45, max_delta=0.0045, crease_deg=35.0)
                noter_aval("lissage après remaillage", np.asarray(maillage_livre.vertices),
                           np.asarray(maillage_livre.faces), time.monotonic() - t0)
                t0 = time.monotonic()
                r_h = hygiene_topologique_glb_mesh(maillage_livre)
                noter_aval("hygiène topologique (2)", np.asarray(maillage_livre.vertices),
                           np.asarray(maillage_livre.faces), time.monotonic() - t0, rapport_de_l_etape=r_h)
            chemin_aval = dossier / (nom + "_aval.ply")
            maillage_livre.export(chemin_aval)
            rapport["fichier_apres_l_aval"] = str(chemin_aval)
            del s_uv, f_uv
    rapport["journal"] = [t for t in journal if isinstance(t, dict)]
    rapport["memoire_carte_pic_torch_go"] = round(torch.cuda.max_memory_allocated() / 1e9, 2)
    rapport["memoire_carte_prise_au_pic_go"] = round((libre_au_depart - libre_minimal[0]) / 1e9, 2)
    chemin = dossier / (nom + ".ply")
    trimesh.Trimesh(_rotation_gltf(points.cpu().numpy()), triangles.cpu().numpy(), process=False).export(chemin)
    rapport["fichier"] = str(chemin)
    del m, v, f, points, triangles
    torch.cuda.empty_cache()
    if juger:
        from juge_3d import impression, solidite

        s = solidite.mesurer(chemin)
        (dossier / (nom + ".solidite.json")).write_text(json.dumps(s, ensure_ascii=False, indent=1), encoding="utf-8")
        i = impression.mesurer(chemin, vertical=(0.0, 1.0, 0.0))
        (dossier / (nom + ".impression.json")).write_text(json.dumps(i, ensure_ascii=False, indent=1),
                                                          encoding="utf-8")
        rapport["juge"] = {"interieur_visible": s.get("interieur_visible"), "morceaux": s.get("morceaux", {}).get("nombre"),
                           "etancheite": i.get("etancheite"),
                           "auto_intersections": {k: w for k, w in (i.get("auto_intersections") or {}).items()
                                                  if not isinstance(w, (dict, list))},
                           "epaisseur_de_paroi": (i.get("epaisseur_de_paroi") or {}).get("relative")}
        if rapport.get("fichier_apres_l_aval"):
            i_aval = impression.mesurer(rapport["fichier_apres_l_aval"], vertical=(0.0, 1.0, 0.0))
            (dossier / (nom + "_aval.impression.json")).write_text(json.dumps(i_aval, ensure_ascii=False, indent=1),
                                                                   encoding="utf-8")
            rapport["juge"]["etancheite_apres_l_aval"] = i_aval.get("etancheite")
    rapport["duree_s"] = round(time.monotonic() - debut, 1)
    (dossier / (nom + ".rejeu.json")).write_text(json.dumps(rapport, ensure_ascii=False, indent=1), encoding="utf-8")
    return rapport


# Vues des planches de contrôle f3d : (nom, azimut, élévation) en degrés, autour de la verticale +Y du fichier
# livré (glTF). La vue de dessus s'arrête à 89° : à 90° la verticale de la caméra devient parallèle au regard.
VUES_F3D = (("face", 0, 0), ("dos", 180, 0), ("dessus", 0, 89))
F3D = "/home/juan/.local/bin/f3d"


def rendre_avec_f3d(fichier: str, dossier: str, nom: str, *, resolution: int = 1024,
                    faces_arriere: tuple[str, ...] = ("hidden", "default")) -> dict[str, Any]:
    """Rendus f3d de contrôle : face, dos et dessus (`VUES_F3D`), faces arrière cachées (une paroi retournée
    devient un trou) puis montrées. Rend les chemins écrits et, pour un rendu qui échoue, son motif ; avec les deux
    types de faces arrière, `pixels_qui_changent_avec_les_faces_arriere` par vue (écart > 24 sur un canal) : une
    paroi retournée visible est un écart, une surface bien tournée n'en donne aucun. Sans grille de sol : f3d cache
    la face arrière de sa grille aussi (mesuré le 28/11/2026, 250 000 à 517 000 pixels d'écart sur un fichier
    sans paroi retournée visible), ce qui noyait la mesure."""
    import subprocess
    from pathlib import Path

    sortie = Path(dossier)
    sortie.mkdir(parents=True, exist_ok=True)
    ecrits: dict[str, Any] = {}
    for vue, azimut, elevation in VUES_F3D:
        for arriere in faces_arriere:
            chemin = sortie / ("%s_%s_%s.png" % (nom, vue, arriere))
            commande = [F3D, str(fichier), "--output", str(chemin), "--resolution", "%d,%d" % (resolution, resolution),
                        "--bg-color", "1,1,1", "--camera-azimuth-angle", str(azimut),
                        "--camera-elevation-angle", str(elevation), "--backface-type", arriere, "--grid=false"]
            fait = subprocess.run(commande, capture_output=True, text=True, timeout=300)
            ecrits["%s_%s" % (vue, arriere)] = str(chemin) if fait.returncode == 0 and chemin.exists() else {
                "motif": (fait.stderr or fait.stdout or "code %d" % fait.returncode)[-300:]}
    if len(faces_arriere) == 2:
        from PIL import Image

        ecarts: dict[str, int] = {}
        for vue, _, _ in VUES_F3D:
            a, b = (ecrits.get("%s_%s" % (vue, arriere)) for arriere in faces_arriere)
            if isinstance(a, str) and isinstance(b, str):
                ia = np.asarray(Image.open(a).convert("RGB"), dtype=np.int16)
                ib = np.asarray(Image.open(b).convert("RGB"), dtype=np.int16)
                ecarts[vue] = int((np.abs(ia - ib).max(axis=2) > 24).sum()) if ia.shape == ib.shape else -1
        ecrits["pixels_qui_changent_avec_les_faces_arriere"] = ecarts
    return ecrits


def bilan_des_rejeux(dossier: str, essais: tuple[str, ...] = ()) -> dict[str, Any]:
    """Tableau des rejeux d'un dossier (`*.rejeu.json`) et des fichiers d'essai donnés (`<chemin sans extension>`,
    dont `.solidite.json` et `.impression.json` existent), sur les mêmes grandeurs : intérieur visible (part et
    pire vue), étanchéité, auto-intersections, aire enfouie, paroi, et, pour un rejeu, la durée de l'orientation
    et la mémoire de la carte. Écrit `comparaison_orientation.json` dans `dossier`."""
    import json
    from pathlib import Path

    def juge(solidite: dict, impression: dict) -> dict[str, Any]:
        et = impression.get("etancheite") or {}
        ai = impression.get("auto_intersections") or {}
        paroi = impression.get("epaisseur_de_paroi") or {}
        iv = solidite.get("interieur_visible") or {}
        return {"interieur_visible": iv.get("part"), "interieur_visible_pire_vue": (iv.get("pire_vue") or {}).get("part"),
                "morceaux": (solidite.get("morceaux") or {}).get("nombre"),
                **{k: et.get(k) for k in ("part_aire_non_orientable", "paires_voisines_incoherentes", "aretes_libres",
                                          "aretes_multiples", "sommets_non_varietes", "faces_en_double", "ferme")},
                "auto_intersections_dans_une_coque": ai.get("dans_une_meme_coque"),
                "part_aire_enfouie": ai.get("part_aire_enfouie"),
                "paroi_mediane": paroi.get("mediane"), "paroi_centile_5": paroi.get("centile_5")}

    lignes: dict[str, Any] = {}
    for chemin in sorted(Path(dossier).glob("*.rejeu.json")):
        r = json.loads(chemin.read_text(encoding="utf-8"))
        base = chemin.with_suffix("").with_suffix("")
        sol, imp = base.with_suffix(".solidite.json"), base.with_suffix(".impression.json")
        if not (sol.exists() and imp.exists()):
            continue
        fin = (r.get("etapes") or [{}])[-1]
        orientation = [t for t in r.get("journal") or [] if t.get("etape") == ETAPE_ORIENTATION]
        o = orientation[-1] if orientation else {}
        lignes[r.get("nom") or base.name] = {
            "branche": "avec remaillage" if r.get("remaillage") else "sans remaillage", "tri": r.get("tri"),
            "orientation": r.get("orientation"), "reglages_orientation": r.get("reglages_orientation"),
            "bouchage": r.get("bouchage"), "faces": fin.get("faces"), "part_des_faces_vues": fin.get("part_des_faces_vues"),
            **juge(json.loads(sol.read_text(encoding="utf-8")), json.loads(imp.read_text(encoding="utf-8"))),
            "duree_orientation_s": o.get("duree_s"), "plis_vus_retires": o.get("plis_vus_retires"),
            "faces_cachees_retirees_sur_une_torsion": o.get("faces_cachees_retirees_sur_une_torsion"),
            "duree_rejeu_s": r.get("duree_s"), "memoire_carte_pic_torch_go": r.get("memoire_carte_pic_torch_go"),
            "memoire_carte_prise_au_pic_go": r.get("memoire_carte_prise_au_pic_go")}
    for essai in essais:
        base = Path(essai)
        sol, imp = base.with_suffix(".solidite.json"), base.with_suffix(".impression.json")
        if sol.exists() and imp.exists():
            lignes["essai:" + base.name] = {"branche": "fichier livré par le générateur", **juge(
                json.loads(sol.read_text(encoding="utf-8")), json.loads(imp.read_text(encoding="utf-8")))}
    bilan = {"schema": SCHEMA, "dossier": str(dossier), "lignes": lignes}
    (Path(dossier) / "comparaison_orientation.json").write_text(json.dumps(bilan, ensure_ascii=False, indent=1),
                                                                encoding="utf-8")
    return bilan


def main(arguments: list[str] | None = None) -> int:
    import argparse
    import json

    arguments = list(sys.argv[1:] if arguments is None else arguments)
    if arguments[:1] == ["bilan"]:
        b = argparse.ArgumentParser(description="Tableau des rejeux et des fichiers d'essai")
        b.add_argument("dossier")
        b.add_argument("--essai", action="append", default=[], help="chemin d'un fichier d'essai, sans extension")
        a_b = b.parse_args(arguments[1:])
        print(json.dumps(bilan_des_rejeux(a_b.dossier, tuple(a_b.essai)), ensure_ascii=False, indent=1))
        return 0
    if arguments[:1] in (["diagnostiquer"], ["aval"], ["bords"]):
        from pathlib import Path

        g = argparse.ArgumentParser(description="Paires incohérentes d'un fichier livré (diagnostiquer), ou ce que "
                                                "l'aval de l'export fait d'une surface orientée (aval), sur processeur")
        g.add_argument("fichier")
        g.add_argument("--sortie", required=True, help="fichier JSON écrit")
        g.add_argument("--remaillage", action="store_true", help="aval : branche avec remaillage (lissage)")
        g.add_argument("--orienter", action="store_true",
                       help="aval : rejouer d'abord la règle 0 et les nappes (vue simulée sans occultation)")
        a_g = g.parse_args(arguments[1:])
        if arguments[0] == "diagnostiquer":
            resultat = diagnostiquer_l_orientation(a_g.fichier)
        elif arguments[0] == "bords":
            resultat = mesurer_les_bords_libres(a_g.fichier)
        else:
            resultat = rejouer_l_aval_sur_processeur(a_g.fichier, remaillage=a_g.remaillage, orienter=a_g.orienter)
        Path(a_g.sortie).parent.mkdir(parents=True, exist_ok=True)
        Path(a_g.sortie).write_text(json.dumps(resultat, ensure_ascii=False, indent=1), encoding="utf-8")
        print(json.dumps({k: w for k, w in resultat.items() if not isinstance(w, (list, dict)) or k == "torsion"},
                         ensure_ascii=False))
        return 0
    if arguments[:1] == ["rendre"]:
        d = argparse.ArgumentParser(description="Rendus f3d de contrôle (face, dos, dessus)")
        d.add_argument("fichier")
        d.add_argument("--sortie", required=True)
        d.add_argument("--nom", required=True)
        a_d = d.parse_args(arguments[1:])
        print(json.dumps(rendre_avec_f3d(a_d.fichier, a_d.sortie, a_d.nom), ensure_ascii=False, indent=1))
        return 0
    if arguments[:1] == ["rejouer"]:
        r = argparse.ArgumentParser(description="Rejouer l'export sans remaillage, mesuré à chaque étape")
        r.add_argument("decode")
        r.add_argument("--sortie", required=True)
        r.add_argument("--nom", required=True)
        r.add_argument("--tri", choices=sorted(ANNEAUX), default=None)
        r.add_argument("--orientation", choices=("native", "vue"), default="native")
        r.add_argument("--bouchage", choices=("natif", "visible"), default="natif")
        r.add_argument("--faces-cible", type=int, default=650_000)
        r.add_argument("--seulement-la-fin", action="store_true", help="ne mesurer que le résultat")
        r.add_argument("--sans-plis", action="store_true", help="orientation : ne pas retirer les plis vus")
        r.add_argument("--remaillage", action="store_true",
                       help="branche avec remaillage par bande (le tri est alors celui du remaillage)")
        r.add_argument("--toute-face-decide", action="store_true",
                       help="orientation : une face vue des deux côtés décide elle aussi")
        r.add_argument("--sans-juge", action="store_true")
        r.add_argument("--aval", action="store_true",
                       help="rejouer aussi la suite de l'export (dépliage UV, hygiène, lissage), mesurée par étape")
        r.add_argument("--sans-regle-0", action="store_true",
                       help="orientation : garder les copies et les faces d'aire nulle (la loi d'avant le 28/11)")
        a_r = r.parse_args(arguments[1:])
        rapport = rejouer_l_export_sans_remaillage(a_r.decode, a_r.sortie, a_r.nom, tri=a_r.tri,
                                                   orientation=a_r.orientation, bouchage=a_r.bouchage,
                                                   faces_cible=a_r.faces_cible,
                                                   mesurer_chaque_etape=not a_r.seulement_la_fin,
                                                   juger=not a_r.sans_juge, remaillage=a_r.remaillage,
                                                   aval=a_r.aval,
                                                   reglages_orientation={
                                                       "retirer_les_plis_vus": not a_r.sans_plis,
                                                       "decision_d_un_seul_cote": not a_r.toute_face_decide,
                                                       "une_face_par_triangle": not a_r.sans_regle_0})
        print(json.dumps({k: rapport.get(k) for k in ("nom", "juge", "duree_s", "memoire_carte_pic_torch_go",
                                                      "memoire_carte_prise_au_pic_go")}, ensure_ascii=False))
        return 0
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
