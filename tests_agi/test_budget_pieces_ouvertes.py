"""Tour 3 de la voie « livraison » (28/11/2026, soir) : la tenue du budget d'usage (`budget_d_usage.tenir`) ne vide ni
ne rétrécit une pièce, et n'écrit aucun fichier hors norme.

Défaut mesuré (banc du 28/11, créneau `exterieur_anime`, « un phare sur une falaise battue par les vagues ») : la
scène du moteur de monde passait de 1 006 949 à 308 877 triangles et le maillage du sable n'en dessinait plus aucun
(accesseurs de compte nul, vues de longueur nulle : 10 manquements à la norme glTF 2.0, livraison refusée) ; la terre
gardait 36 triangles, l'eau 58. Diagnostic (carnet `vague_20261128/livraison.md`, Tour 3) : la part du budget des
maillages libres tombait à 0, et rien ne bornait l'écart d'une pièce ouverte, dont les bords glissent le long
d'eux-mêmes jusqu'à ce que la pièce disparaisse.

Chaque test construit un cas à réponse connue et vérifie la loi par une mesure indépendante du module :

  (a) écart borné dans les DEUX sens : tout point de la surface d'origine est à moins de la tolérance de la surface
      réduite, et réciproquement (distance point–triangle exacte sur des points semés sur les deux surfaces, bords
      compris) ; la tolérance est la moitié d'une couche du juge (`juge_3d.solidite` : 1,5 pixel de sa trame de
      `RESOLUTION` rayons sur le rayon englobant) prise sur la pièce elle-même ;
  (b) aucune pièce ne disparaît : chaque primitive garde une surface non dégénérée ; un budget qui ne peut pas être
      tenu sans cela ne l'est pas, et le rapport le dit ;
  (c) aucun fichier écrit ne porte de primitive sans triangle, d'accesseur de compte nul ni de vue vide, et un
      fichier où l'instrument du juge relève plus de manquements à la norme que dans l'original n'est pas écrit ;
  (d) les mêmes lois au second palier (recuisson).

Preuves : application/output/3d/juge/vague_20261128/livraison_preuves/tour3/tests/.
"""
from __future__ import annotations

import io
import json
import sys
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
SERVICES = ROOT / "application" / "python-services"
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(SERVICES))

import budget_d_usage  # noqa: E402
from juge_3d import fichier as instrument_fichier  # noqa: E402
from juge_3d import solidite  # noqa: E402
from monde import animation_gltf, glb_lecture  # noqa: E402

PREUVES = ROOT / "application" / "output" / "3d" / "juge" / "vague_20261128" / "livraison_preuves" / "tour3" / "tests"


def _preuve(nom: str, contenu) -> None:
    PREUVES.mkdir(parents=True, exist_ok=True)
    (PREUVES / nom).write_text(json.dumps(contenu, ensure_ascii=False, indent=1, default=str), encoding="utf-8")


# ── construction des cas ─────────────────────────────────────────────────────────────────────────────────────────

def _grille(nx, ny, x0=0.0, y0=0.0, dx=1.0, dy=1.0, garder=None):
    """Grille plate (plan y = 0) de nx × ny cellules sur [x0, x0+dx] × [z0, z0+dy] ; `garder(cx, cz)` choisit les
    cellules (centre de la cellule). Rend (positions, uv, faces), sommets partagés, orientation +y."""
    xs = np.linspace(x0, x0 + dx, nx + 1)
    zs = np.linspace(y0, y0 + dy, ny + 1)
    X, Z = np.meshgrid(xs, zs, indexing="ij")
    pos = np.stack([X.ravel(), np.zeros(X.size), Z.ravel()], axis=1)
    uv = np.stack([(X.ravel() - x0) / dx, (Z.ravel() - y0) / dy], axis=1)
    faces = []
    for i in range(nx):
        for j in range(ny):
            cx, cz = x0 + (i + 0.5) * dx / nx, y0 + (j + 0.5) * dy / ny
            if garder is not None and not garder(cx, cz):
                continue
            a, b, c, d = i * (ny + 1) + j, (i + 1) * (ny + 1) + j, (i + 1) * (ny + 1) + j + 1, i * (ny + 1) + j + 1
            faces += [(a, c, b), (a, d, c)]
    faces = np.asarray(faces, np.int64)
    utiles, locales = np.unique(faces.reshape(-1), return_inverse=True)
    return pos[utiles], uv[utiles], locales.reshape(-1, 3)


def _sphere(rayon, centre, paralleles, meridiens):
    """Sphère fermée, un seul sommet à chaque pôle (aucune face dégénérée)."""
    t = np.linspace(0.0, np.pi, paralleles + 1)[1:-1]
    p = np.linspace(0.0, 2 * np.pi, meridiens, endpoint=False)
    T, P = np.meshgrid(t, p, indexing="ij")
    anneaux = np.stack([np.sin(T) * np.cos(P), np.cos(T), np.sin(T) * np.sin(P)], axis=-1).reshape(-1, 3)
    pos = np.concatenate([[[0, 1, 0]], anneaux, [[0, -1, 0]]]) * rayon + np.asarray(centre, np.float64)
    n = len(t)
    faces = []
    for j in range(meridiens):
        faces.append((0, 1 + (j + 1) % meridiens, 1 + j))
    for i in range(n - 1):
        for j in range(meridiens):
            a, b = 1 + i * meridiens + j, 1 + i * meridiens + (j + 1) % meridiens
            faces += [(a, b, b + meridiens), (a, b + meridiens, a + meridiens)]
    bas = len(pos) - 1
    for j in range(meridiens):
        faces.append((bas, 1 + (n - 1) * meridiens + j, 1 + (n - 1) * meridiens + (j + 1) % meridiens))
    uv = np.zeros((len(pos), 2))
    return pos, uv, np.asarray(faces, np.int64)


def _ruban(rayon=1.0, longueur=2.0, n_arc=64, n_long=16):
    """Demi-cylindre ouvert (ruban courbe) : une pièce ouverte qui n'est pas plane."""
    a = np.linspace(0.0, np.pi, n_arc + 1)
    z = np.linspace(0.0, longueur, n_long + 1)
    A, Z = np.meshgrid(a, z, indexing="ij")
    pos = np.stack([rayon * np.cos(A).ravel(), rayon * np.sin(A).ravel(), Z.ravel()], axis=1)
    uv = np.stack([A.ravel() / np.pi, Z.ravel() / longueur], axis=1)
    faces = []
    for i in range(n_arc):
        for j in range(n_long):
            p, q, r, s = i * (n_long + 1) + j, (i + 1) * (n_long + 1) + j, (i + 1) * (n_long + 1) + j + 1, \
                i * (n_long + 1) + j + 1
            faces += [(p, q, r), (p, r, s)]
    return pos, uv, np.asarray(faces, np.int64)


def _couture_au_milieu(pos, uv, faces, x_couture):
    """Coupe l'atlas le long de x = x_couture : les sommets de la ligne sont doublés, chaque moitié a son îlot."""
    pos, uv = pos.copy(), uv.copy()
    sur = np.flatnonzero(np.isclose(pos[:, 0], x_couture))
    centres = pos[faces].mean(axis=1)[:, 0]
    droite = centres > x_couture
    nouveau = {int(s): len(pos) + k for k, s in enumerate(sur)}
    pos = np.concatenate([pos, pos[sur]])
    uv_d = uv[sur].copy()
    uv = np.concatenate([uv, uv_d])
    faces = faces.copy()
    for f in np.flatnonzero(droite):
        faces[f] = [nouveau.get(int(s), int(s)) for s in faces[f]]
    gauche_ids = np.unique(faces[~droite].reshape(-1))
    droite_ids = np.unique(faces[droite].reshape(-1))
    uv[gauche_ids, 0] = 0.45 * uv[gauche_ids, 0]
    uv[droite_ids, 0] = 0.55 + 0.45 * uv[droite_ids, 0]
    return pos, uv, faces


def _ilots_par_face(pos, uv, faces):
    """Chaque face devient son propre îlot d'atlas (coins non partagés) : le palier exact ne peut rien retirer,
    seul le second palier (recuisson) le peut."""
    p = pos[faces.reshape(-1)]
    n = len(faces)
    cote = int(np.ceil(np.sqrt(n)))
    u = np.zeros((3 * n, 2))
    for f in range(n):
        i, j = divmod(f, cote)
        base = np.array([i, j], np.float64) / cote
        u[3 * f:3 * f + 3] = base + np.array([[0.1, 0.1], [0.9, 0.1], [0.1, 0.9]]) / cote
    return p, u, np.arange(3 * n).reshape(-1, 3)


def _normales(pos, faces):
    n = np.zeros_like(pos)
    nf = np.cross(pos[faces[:, 1]] - pos[faces[:, 0]], pos[faces[:, 2]] - pos[faces[:, 0]])
    for s in range(3):
        np.add.at(n, faces[:, s], nf)
    longueur = np.linalg.norm(n, axis=1, keepdims=True)
    return np.where(longueur > 0, n / np.maximum(longueur, 1e-30), np.array([0.0, 1.0, 0.0]))


def _glb(chemin, maillages, texture=True):
    """GLB à la main : `maillages` est une liste de maillages (un nœud chacun), chacun une liste de primitives
    (positions, uv, faces) ; une matière par primitive, une texture partagée."""
    gltf = {"asset": {"version": "2.0"}, "scene": 0, "scenes": [{"nodes": list(range(len(maillages)))}],
            "nodes": [{"mesh": i, "name": "piece_%d" % i} for i in range(len(maillages))],
            "meshes": [], "accessors": [], "bufferViews": [], "buffers": [{}], "materials": []}
    binaire = bytearray()

    def vue(octets: bytes, cible=None) -> int:
        while len(binaire) % 4:
            binaire.append(0)
        v = {"buffer": 0, "byteOffset": len(binaire), "byteLength": len(octets)}
        if cible:
            v["target"] = cible
        binaire.extend(octets)
        gltf["bufferViews"].append(v)
        return len(gltf["bufferViews"]) - 1

    def acc(valeurs, ct, type_, bornes=False, cible=34962) -> int:
        v = np.ascontiguousarray(valeurs)
        a = {"bufferView": vue(v.tobytes(), cible), "componentType": ct, "count": int(len(v)), "type": type_}
        if bornes:
            a["min"], a["max"] = v.min(axis=0).tolist(), v.max(axis=0).tolist()
        gltf["accessors"].append(a)
        return len(gltf["accessors"]) - 1

    if texture:
        tampon = io.BytesIO()
        damier = (np.indices((64, 64)).sum(axis=0) % 2 * 200 + 30).astype(np.uint8)
        Image.fromarray(np.stack([damier] * 3, axis=-1)).save(tampon, "PNG")
        gltf["images"] = [{"bufferView": vue(tampon.getvalue()), "mimeType": "image/png"}]
        gltf["textures"] = [{"source": 0, "sampler": 0}]
        gltf["samplers"] = [{"wrapS": 33071, "wrapT": 33071}]
    for i_m, prims in enumerate(maillages):
        mesh = {"name": "piece_%d" % i_m, "primitives": []}
        for pos, uv, faces in prims:
            matiere = {"name": "matiere_%d" % len(gltf["materials"]),
                       "pbrMetallicRoughness": {"metallicFactor": 0.0, "roughnessFactor": 0.6}}
            if texture:
                matiere["pbrMetallicRoughness"]["baseColorTexture"] = {"index": 0}
            gltf["materials"].append(matiere)
            attributs = {"POSITION": acc(pos.astype(np.float32), 5126, "VEC3", True),
                         "NORMAL": acc(_normales(pos, faces).astype(np.float32), 5126, "VEC3")}
            if texture:
                attributs["TEXCOORD_0"] = acc(uv.astype(np.float32), 5126, "VEC2")
            mesh["primitives"].append({"attributes": attributs, "material": len(gltf["materials"]) - 1, "mode": 4,
                                       "indices": acc(faces.reshape(-1).astype(np.uint32), 5125, "SCALAR",
                                                      cible=34963)})
        gltf["meshes"].append(mesh)
    animation_gltf._ecrire(Path(chemin), gltf, binaire)
    return Path(chemin)


# ── mesures indépendantes du module ──────────────────────────────────────────────────────────────────────────────

def _lire_primitives(chemin):
    """[(maillage, primitive, positions (n,3), faces (k,3), uv ou None)] lus dans le fichier (nœuds sans transformée)."""
    gltf, binaire = glb_lecture.lire(chemin)
    sortie = []
    for i_m, mesh in enumerate(gltf["meshes"]):
        for i_p, prim in enumerate(mesh["primitives"]):
            attrs = prim["attributes"]
            pos = budget_d_usage._reel(gltf, budget_d_usage._brut(gltf, binaire, attrs["POSITION"]), attrs["POSITION"])
            faces = budget_d_usage._brut(gltf, binaire, prim["indices"]).reshape(-1).astype(np.int64).reshape(-1, 3) \
                if gltf["accessors"][prim["indices"]]["count"] else np.zeros((0, 3), np.int64)
            uv = budget_d_usage._reel(gltf, budget_d_usage._brut(gltf, binaire, attrs["TEXCOORD_0"]),
                                      attrs["TEXCOORD_0"]) if "TEXCOORD_0" in attrs else None
            sortie.append((i_m, i_p, pos, faces, uv))
    return sortie


def _aire(pos, faces) -> float:
    if not len(faces):
        return 0.0
    return float(0.5 * np.linalg.norm(np.cross(pos[faces[:, 1]] - pos[faces[:, 0]],
                                                pos[faces[:, 2]] - pos[faces[:, 0]]), axis=1).sum())


def _tolerance(pos, maillage) -> float:
    """La plus grande de deux mesures du juge : sa distance de contact (`solidite.CONTACT_RELATIF`) prise sur la
    diagonale de la boîte de la pièce, et une couche de sa trame sur le maillage entier (1,5 pixel de
    `solidite.RESOLUTION` rayons sur le rayon englobant, centre de la boîte). Définition reprise du juge,
    indépendante du module (le module peut être plus strict : paroi mince)."""
    centre = 0.5 * (maillage.max(axis=0) + maillage.min(axis=0))
    rayon = float(np.linalg.norm(maillage - centre, axis=1).max())
    return float(max(solidite.CONTACT_RELATIF * np.linalg.norm(pos.max(axis=0) - pos.min(axis=0)),
                     1.5 * 2.0 * rayon / (solidite.RESOLUTION - 1)))


def _semis(pos, faces, par_arete=6):
    """Points sur la surface : sommets, points le long de chaque arête, centres des faces."""
    if not len(faces):
        return np.zeros((0, 3))
    a, b, c = pos[faces[:, 0]], pos[faces[:, 1]], pos[faces[:, 2]]
    points = [pos[np.unique(faces.reshape(-1))], (a + b + c) / 3.0]
    for t in np.linspace(0.0, 1.0, par_arete + 2)[1:-1]:
        points += [a + t * (b - a), b + t * (c - b), c + t * (a - c)]
    return np.concatenate(points)


def _point_triangle(P, A, B, C) -> np.ndarray:
    """Distance exacte, paire par paire, d'un point à un triangle : projection dans le plan si elle tombe dedans,
    sinon le plus proche des trois côtés."""
    ab, ac = B - A, C - A
    n = np.cross(ab, ac)
    n2 = np.maximum(np.sum(n * n, -1), 1e-300)
    ap = P - A
    t = np.sum(ap * n, -1) / n2
    Q = P - n * t[:, None]
    # coordonnées barycentriques de la projection
    v0, v1, v2 = ab, ac, Q - A
    d00, d01, d11 = np.sum(v0 * v0, -1), np.sum(v0 * v1, -1), np.sum(v1 * v1, -1)
    d20, d21 = np.sum(v2 * v0, -1), np.sum(v2 * v1, -1)
    den = np.where(d00 * d11 - d01 * d01 == 0, 1e-300, d00 * d11 - d01 * d01)
    b1 = (d11 * d20 - d01 * d21) / den
    b2 = (d00 * d21 - d01 * d20) / den
    dedans = (b1 >= 0) & (b2 >= 0) & (b1 + b2 <= 1)
    d_plan = np.where(dedans, np.abs(t) * np.sqrt(n2), np.inf)

    def seg(P0, P1):
        e = P1 - P0
        s = np.clip(np.sum((P - P0) * e, -1) / np.maximum(np.sum(e * e, -1), 1e-300), 0.0, 1.0)
        return np.linalg.norm(P - (P0 + e * s[:, None]), axis=-1)

    return np.minimum.reduce([d_plan, seg(A, B), seg(B, C), seg(C, A)])


def _distance_a_la_surface(points, pos, faces) -> np.ndarray:
    """Distance exacte de chaque point au maillage. Candidats exacts : un triangle dont le centre est à plus de
    (distance au triangle du centre le plus proche) + (plus grand rayon d'un triangle) ne peut pas être plus près."""
    from scipy.spatial import cKDTree
    if not len(faces):
        return np.full(len(points), np.inf)
    A, B, C = pos[faces[:, 0]], pos[faces[:, 1]], pos[faces[:, 2]]
    centres = (A + B + C) / 3.0
    rayon = float(np.max(np.linalg.norm(np.stack([A, B, C]) - centres, axis=-1)))
    arbre = cKDTree(centres)
    _, premier = arbre.query(points)
    haut = _point_triangle(points, A[premier], B[premier], C[premier])
    sortie = haut.copy()
    for debut in range(0, len(points), 4096):
        bloc = np.arange(debut, min(debut + 4096, len(points)))
        voisins = arbre.query_ball_point(points[bloc], r=haut[bloc] + rayon + 1e-12)
        longueurs = np.fromiter((len(v) for v in voisins), np.int64, len(voisins))
        i = np.repeat(bloc, longueurs)
        f = np.concatenate([np.asarray(v, np.int64) for v in voisins])
        d = _point_triangle(points[i], A[f], B[f], C[f])
        np.minimum.at(sortie, i, d)
    return sortie


def _ecarts(avant, apres):
    """(écart de l'origine vers le réduit, écart du réduit vers l'origine) : max des distances point–surface."""
    (pa, fa), (pb, fb) = avant, apres
    vers_reduit = _distance_a_la_surface(_semis(pa, fa), pb, fb)
    vers_origine = _distance_a_la_surface(_semis(pb, fb), pa, fa)
    return float(vers_reduit.max()) if len(vers_reduit) else 0.0, \
        float(vers_origine.max()) if len(vers_origine) else 0.0


def _norme(chemin) -> dict:
    m = instrument_fichier.mesurer(Path(chemin))
    v = m.get("validite") or {}
    return {"erreurs": v.get("nombre_erreurs"), "familles": {k: n for k, n in (v.get("erreurs_par_famille") or {}).items()
                                                            if n},
            "triangles": (m.get("contenu") or {}).get("triangles_dessines")}


def _juger_pieces(avant, apres, nom):
    """Pour chaque primitive : faces, aire, écarts dans les deux sens, tolérance ; et la norme du fichier écrit."""
    lu_avant, lu_apres = _lire_primitives(avant), _lire_primitives(apres)
    par_maillage = {}
    for i_m, _, pa, fa, _ in lu_avant:
        if len(fa):
            par_maillage.setdefault(i_m, []).append(pa[np.unique(fa.reshape(-1))])
    par_maillage = {i_m: np.concatenate(v) for i_m, v in par_maillage.items()}
    pieces = []
    for (i_m, i_p, pa, fa, _), (_, _, pb, fb, _) in zip(lu_avant, lu_apres):
        ecart_vers_reduit, ecart_vers_origine = _ecarts((pa, fa), (pb, fb))
        pieces.append({"maillage": i_m, "primitive": i_p, "faces_avant": int(len(fa)), "faces_apres": int(len(fb)),
                       "aire_avant": _aire(pa, fa), "aire_apres": _aire(pb, fb), "tolerance": _tolerance(pa[np.unique(fa.reshape(-1))], par_maillage[i_m]),
                       "ecart_origine_vers_reduit": ecart_vers_reduit, "ecart_reduit_vers_origine": ecart_vers_origine})
    mesure = {"pieces": pieces, "norme_apres": _norme(apres)}
    _preuve(nom, mesure)
    return mesure


def _tenue(piece, perimetre=None):
    """Une pièce tenue : non vide, écarts sous la tolérance (à l'arrondi flottant 32 bits près), aire gardée à la
    tolérance près sur son contour quand le contour est connu."""
    marge = piece["tolerance"] * (1.0 + 1e-3) + 1e-6
    assert piece["faces_apres"] >= 1, piece
    assert piece["aire_apres"] > 0.0, piece
    assert piece["ecart_origine_vers_reduit"] <= marge, piece
    assert piece["ecart_reduit_vers_origine"] <= marge, piece
    if perimetre is not None:
        assert abs(piece["aire_apres"] - piece["aire_avant"]) <= piece["tolerance"] * perimetre + 1e-9, piece


def _copie(tmp_path, chemin):
    sortie = tmp_path / (Path(chemin).stem + "_reduit.glb")
    return sortie


# ── (a) et (b) : pièces plates ouvertes à côté d'un objet dense ─────────────────────────────────────────────────

@pytest.mark.parametrize("cellules", [1, 32])
def test_un_carre_plat_ouvert_a_cote_d_un_objet_dense_garde_son_contour_son_aire_et_le_fichier_reste_valide(
        tmp_path, cellules):
    """Carré plat ouvert de 2 (une cellule) ou 2 048 triangles (32 × 32) à côté d'une sphère dense de 20 000
    triangles, budget de 10 triangles : impossible à tenir sans toucher au carré. Le carré garde son contour et son
    aire à la tolérance près, le fichier est valide et le rapport dit que le budget n'est pas tenu."""
    carre = _grille(cellules, cellules, x0=2.0, y0=-0.5)
    sphere = _sphere(0.5, (0.0, 0.0, 0.0), 100, 100)
    source = _glb(tmp_path / "carre_et_sphere.glb", [[carre], [sphere]])
    sortie = _copie(tmp_path, source)
    rapport = budget_d_usage.tenir(source, 10, sortie)
    mesure = _juger_pieces(source, sortie if sortie.exists() else source, "carre_%d_cellules.json" % cellules)
    mesure["rapport"] = {k: rapport.get(k) for k in ("atteint", "motif", "triangles_avant", "triangles_apres", "palier")}
    _preuve("carre_%d_cellules.json" % cellules, mesure)
    assert mesure["norme_apres"]["erreurs"] == 0, mesure["norme_apres"]
    _tenue(mesure["pieces"][0], perimetre=4.0)
    assert mesure["pieces"][1]["faces_apres"] >= 1
    assert rapport["atteint"] is False and rapport.get("motif"), rapport


def test_une_bande_plate_a_coin_rentrant_garde_son_coin(tmp_path):
    """Bande en L (le carré [0, 2]² privé de [1, 2]²), 1 536 triangles, budget de 2 : un L demande au moins quatre
    triangles. Le coin rentrant reste (aucun point du réduit dans l'encoche au-delà de la tolérance) et les bords ne
    reculent pas."""
    bande = _grille(32, 32, dx=2.0, dy=2.0, garder=lambda x, z: not (x > 1.0 and z > 1.0))
    source = _glb(tmp_path / "bande_en_l.glb", [[bande]])
    sortie = _copie(tmp_path, source)
    rapport = budget_d_usage.tenir(source, 2, sortie)
    mesure = _juger_pieces(source, sortie if sortie.exists() else source, "bande_en_l.json")
    lu = _lire_primitives(sortie if sortie.exists() else source)[0]
    coin = np.array([[1.0, 0.0, 1.0]])
    mesure["distance_du_coin_rentrant"] = float(_distance_a_la_surface(coin, lu[2], lu[3])[0])
    mesure["rapport"] = {k: rapport.get(k) for k in ("atteint", "motif", "triangles_apres", "palier")}
    _preuve("bande_en_l.json", mesure)
    assert mesure["norme_apres"]["erreurs"] == 0
    _tenue(mesure["pieces"][0], perimetre=8.0)
    assert mesure["distance_du_coin_rentrant"] <= mesure["pieces"][0]["tolerance"]
    assert rapport["atteint"] is False and rapport.get("motif")


def test_une_piece_plate_texturee_avec_couture_garde_son_contour_et_son_atlas(tmp_path):
    """Carré plat de 2 048 triangles, atlas coupé en deux îlots le long de x = ½ (sommets doublés) : la couture et le
    contour restent, chaque sommet écrit garde sa position ET sa coordonnée de texture d'origine."""
    pos, uv, faces = _couture_au_milieu(*_grille(32, 32), x_couture=0.5)
    source = _glb(tmp_path / "plaque_cousue.glb", [[(pos, uv, faces)]])
    sortie = _copie(tmp_path, source)
    rapport = budget_d_usage.tenir(source, 2, sortie, recuisson=False)
    cible = sortie if sortie.exists() else source
    mesure = _juger_pieces(source, cible, "plaque_cousue.json")
    lu = _lire_primitives(cible)[0]
    couples = {(tuple(np.round(p, 6)), tuple(np.round(t, 6)))
               for p, t in zip(pos.astype(np.float32).astype(np.float64), uv.astype(np.float32).astype(np.float64))}
    hors = sum((tuple(np.round(p, 6)), tuple(np.round(t, 6))) not in couples for p, t in zip(lu[2], lu[4]))
    mesure["sommets_hors_de_l_origine"] = int(hors)
    mesure["rapport"] = {k: rapport.get(k) for k in ("atteint", "motif", "triangles_apres", "palier")}
    _preuve("plaque_cousue.json", mesure)
    assert mesure["norme_apres"]["erreurs"] == 0
    _tenue(mesure["pieces"][0], perimetre=4.0)
    assert hors == 0
    assert rapport["atteint"] is False and rapport.get("motif")


def test_une_scene_a_plusieurs_primitives_garde_chacune_meme_la_minuscule(tmp_path):
    """Un maillage à trois primitives (trois matières) : sphère dense, plaque plate, et une pièce minuscule (un
    millième de la scène) posée à l'écart ; un second maillage porte une plaque et une pièce minuscule dans la MÊME
    primitive (deux composantes). Budget de 10. Chaque primitive et chaque composante garde une surface non
    dégénérée, sous sa propre tolérance ; le fichier est valide."""
    sphere = _sphere(1.0, (0.0, 0.0, 0.0), 60, 60)
    plaque = _grille(16, 16, x0=2.0, y0=-1.0, dx=2.0, dy=2.0)
    minuscule = _grille(4, 4, x0=5.0, y0=0.0, dx=0.004, dy=0.004)
    p2, u2, f2 = _grille(16, 16, x0=-4.0, y0=-1.0, dx=2.0, dy=2.0)
    pm, um, fm = _grille(2, 2, x0=-5.0, y0=0.0, dx=0.004, dy=0.004)
    double = (np.concatenate([p2, pm]), np.concatenate([u2, um]), np.concatenate([f2, fm + len(p2)]))
    source = _glb(tmp_path / "scene_primitives.glb", [[sphere, plaque, minuscule], [double]])
    sortie = _copie(tmp_path, source)
    rapport = budget_d_usage.tenir(source, 10, sortie)
    cible = sortie if sortie.exists() else source
    mesure = _juger_pieces(source, cible, "scene_primitives.json")
    lu = _lire_primitives(cible)
    pos_d, faces_d = lu[3][2], lu[3][3]
    centres = pos_d[faces_d].mean(axis=1) if len(faces_d) else np.zeros((0, 3))
    mesure["composante_minuscule_du_second_maillage"] = {
        "faces": int((centres[:, 0] < -4.5).sum()) if len(centres) else 0,
        "aire": _aire(pos_d, faces_d[centres[:, 0] < -4.5]) if len(centres) else 0.0}
    mesure["rapport"] = {k: rapport.get(k) for k in ("atteint", "motif", "triangles_apres", "palier")}
    _preuve("scene_primitives.json", mesure)
    assert mesure["norme_apres"]["erreurs"] == 0, mesure["norme_apres"]
    for piece, perimetre in zip(mesure["pieces"], (None, 8.0, 0.016, None)):
        _tenue(piece, perimetre=perimetre)
    assert mesure["composante_minuscule_du_second_maillage"]["faces"] >= 1
    assert mesure["composante_minuscule_du_second_maillage"]["aire"] >= 0.5 * 0.004 ** 2
    assert rapport["atteint"] is False and rapport.get("motif")


def test_un_ruban_courbe_ouvert_garde_sa_courbure_et_ses_bords(tmp_path):
    """Demi-cylindre ouvert de rayon 1 et de longueur 2 (2 048 triangles), budget de 20 : la pièce n'est pas plane,
    ses bords sont des arcs et des droites. Les écarts restent sous la tolérance dans les deux sens."""
    ruban = _ruban()
    source = _glb(tmp_path / "ruban.glb", [[ruban]])
    sortie = _copie(tmp_path, source)
    rapport = budget_d_usage.tenir(source, 20, sortie)
    mesure = _juger_pieces(source, sortie if sortie.exists() else source, "ruban_courbe.json")
    mesure["rapport"] = {k: rapport.get(k) for k in ("atteint", "motif", "triangles_apres", "palier")}
    _preuve("ruban_courbe.json", mesure)
    assert mesure["norme_apres"]["erreurs"] == 0
    _tenue(mesure["pieces"][0], perimetre=2 * np.pi + 4.0)
    assert rapport["atteint"] is False and rapport.get("motif")


def test_un_budget_tenable_l_est_toujours_et_les_pieces_plates_tombent_a_leur_minimum(tmp_path):
    """Contre-épreuve : la borne ne fige pas une pièce plate. Le carré de 2 048 triangles seul, budget de 2 : un carré
    plat se dit exactement en deux triangles, la loi y arrive sans écart."""
    source = _glb(tmp_path / "carre_seul.glb", [[_grille(32, 32)]])
    sortie = _copie(tmp_path, source)
    rapport = budget_d_usage.tenir(source, 2, sortie)
    mesure = _juger_pieces(source, sortie, "carre_seul_budget_tenable.json")
    mesure["rapport"] = {k: rapport.get(k) for k in ("atteint", "motif", "triangles_apres", "palier")}
    _preuve("carre_seul_budget_tenable.json", mesure)
    assert rapport["atteint"] is True, rapport
    assert mesure["pieces"][0]["faces_apres"] == 2
    _tenue(mesure["pieces"][0], perimetre=4.0)


# ── (d) : le second palier (recuisson) ───────────────────────────────────────────────────────────────────────────

def test_au_second_palier_la_bande_a_coin_rentrant_garde_son_coin_et_le_fichier_reste_valide(tmp_path):
    """La bande en L avec un îlot d'atlas par face : le palier exact ne peut rien retirer (chaque arête est une
    couture), seul le second palier refait l'atlas. Budget de 2 : mêmes lois qu'au premier palier."""
    pos, uv, faces = _ilots_par_face(*_grille(16, 16, dx=2.0, dy=2.0, garder=lambda x, z: not (x > 1.0 and z > 1.0)))
    source = _glb(tmp_path / "bande_en_l_ilots.glb", [[(pos, uv, faces)]])
    sortie = _copie(tmp_path, source)
    rapport = budget_d_usage.tenir(source, 2, sortie)
    cible = sortie if sortie.exists() else source
    mesure = _juger_pieces(source, cible, "bande_en_l_recuisson.json")
    mesure["rapport"] = {k: rapport.get(k) for k in ("atteint", "motif", "triangles_apres", "palier")}
    mesure["paliers"] = [{k: v for k, v in p.items() if k in ("palier", "faces_apres_reduction", "motif")}
                         for p in rapport.get("paliers") or []]
    _preuve("bande_en_l_recuisson.json", mesure)
    assert [p["palier"] for p in mesure["paliers"]] == ["exact", "recuisson"], mesure["paliers"]
    assert mesure["norme_apres"]["erreurs"] == 0
    _tenue(mesure["pieces"][0], perimetre=8.0)
    assert rapport["atteint"] is False and rapport.get("motif")


def test_au_second_palier_un_budget_tenable_est_tenu_sans_ecart(tmp_path):
    """Contre-épreuve du second palier : la même bande en L, budget de 8 (un L se dit en quatre triangles) : le
    second palier tient le budget, et les écarts restent sous la tolérance."""
    pos, uv, faces = _ilots_par_face(*_grille(16, 16, dx=2.0, dy=2.0, garder=lambda x, z: not (x > 1.0 and z > 1.0)))
    source = _glb(tmp_path / "bande_en_l_ilots_8.glb", [[(pos, uv, faces)]])
    sortie = _copie(tmp_path, source)
    rapport = budget_d_usage.tenir(source, 8, sortie)
    mesure = _juger_pieces(source, sortie, "bande_en_l_recuisson_tenable.json")
    mesure["rapport"] = {k: rapport.get(k) for k in ("atteint", "motif", "triangles_apres", "palier")}
    _preuve("bande_en_l_recuisson_tenable.json", mesure)
    assert rapport["atteint"] is True and rapport["palier"] == "recuisson", rapport
    assert mesure["norme_apres"]["erreurs"] == 0
    _tenue(mesure["pieces"][0], perimetre=8.0)


# ── (c) : invariant d'écriture ───────────────────────────────────────────────────────────────────────────────────

def _deux_plaques(tmp_path):
    return _glb(tmp_path / "deux_plaques.glb", [[_grille(16, 16), _grille(16, 16, x0=2.0)]])


def test_un_fichier_qui_porterait_une_primitive_vide_n_est_pas_ecrit(tmp_path, monkeypatch):
    """La réduction est faussée pour vider la seconde primitive (ce que faisait une part de budget nulle) : le
    fichier récrit porterait une primitive sans triangle, des accesseurs de compte nul et des vues vides. L'original
    reste, octet pour octet, et le motif le dit."""
    source = _deux_plaques(tmp_path)
    octets = source.read_bytes()
    vrai = budget_d_usage._Maillage.reduire

    def vider(self, cible, journal):
        vrai(self, cible, journal)
        self.vivant[self.etiquette == 1] = False

    monkeypatch.setattr(budget_d_usage._Maillage, "reduire", vider)
    rapport = budget_d_usage.tenir(source, 100, recuisson=False)
    _preuve("primitive_videe_non_ecrite.json", {k: rapport.get(k) for k in ("modifie", "atteint", "motif", "paliers")})
    assert source.read_bytes() == octets
    assert rapport["modifie"] is False
    assert "norme" in (rapport.get("motif") or "") or any("norme" in (p.get("motif") or "")
                                                          for p in rapport.get("paliers") or []), rapport


def test_un_fichier_ou_le_juge_releve_plus_de_manquements_que_dans_l_original_n_est_pas_ecrit(tmp_path, monkeypatch):
    """La récriture est faussée pour omettre les bornes min/max d'une POSITION (exigées par la norme) : le fichier
    serait lisible, ses primitives pleines, mais le juge y relèverait un manquement que l'original n'a pas. L'original
    reste et le motif nomme la norme."""
    source = _deux_plaques(tmp_path)
    octets = source.read_bytes()
    assert _norme(source)["erreurs"] == 0
    vrai = budget_d_usage._ajouter_accesseur_brut

    def sans_bornes(gltf, binaire, modele, valeurs, bornes, cible=34962):
        return vrai(gltf, binaire, modele, valeurs, False, cible)

    monkeypatch.setattr(budget_d_usage, "_ajouter_accesseur_brut", sans_bornes)
    rapport = budget_d_usage.tenir(source, 100, recuisson=False)
    _preuve("manquement_de_norme_non_ecrit.json", {k: rapport.get(k) for k in ("modifie", "atteint", "motif",
                                                                                "paliers")})
    assert source.read_bytes() == octets
    assert rapport["modifie"] is False
    assert any("norme" in (p.get("motif") or "") for p in rapport.get("paliers") or []), rapport
