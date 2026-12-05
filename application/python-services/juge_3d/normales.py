"""Normales qu'une livraison MONTRE, mesurées contre la surface dont elle est tirée.

Le module mesure ; il ne juge pas. Il répond à une seule question : la normale qu'un lecteur glTF éclaire en chaque
point de l'image — normale du maillage perturbée par sa `normalTexture` — est-elle celle de la vraie surface ?
Une carte de normales inventée depuis la couleur (une bande peinte devient une bosse) éloigne la livraison de la
surface ; une carte cuite depuis la surface fine l'en rapproche. Seule la mesure le dit.

Mesure. Le modèle livré et la surface de référence (maillage décodé du générateur, ou toute surface fine du même
objet, dans le même repère) sont rendus depuis des directions réparties sur la sphère (spirale de Fibonacci),
caméra orthographique commune, tampon de profondeur :

- **normale livrée** : la normale de sommet (NORMAL) interpolée et normalisée, perturbée par la carte de normales
  dans le repère tangent glTF 2.0 (§ 3.9.3) : T = TANGENT interpolée et orthogonalisée sur N, B = N × T · w ; valeur
  de la carte = normalize((2c − 1) × (scale, scale, 1)). La carte est lue en bilinéaire au niveau de mipmap de
  l'empreinte du pixel (règle d'OpenGL, comme `juge_3d.rendu`). Une face vue par son envers est retournée (glTF :
  « double-sided lighting ») si son matériau est `doubleSided`, éliminée sinon (le lecteur montre alors ce qui est
  derrière). Sans TANGENT dans le fichier, le repère est celui que glTF demande au lecteur de reconstruire
  (MikkTSpace) ; `normales_cuites.repere_tangent` l'approche (tangentes de faces accumulées sur les sommets avec
  le poids de l'angle, sens majoritaire) et le rapport donne l'écart à un second lecteur réel, celui qui prend le
  repère des dérivées d'écran de chaque face (three.js sans tangentes) : c'est l'incertitude due au repère ;
- **normale de référence** : normale géométrique de la facette touchée, tournée vers la caméra (une surface
  décodée n'est pas orientée). Ses couches internes ne comptent pas : le tampon de profondeur ne montre que la
  première surface, celle que le tri par visibilité de `paroi_exterieure` garderait ;
- chaque pixel est sur-échantillonné (S × S sous-pixels) et les normales y sont moyennées : les deux surfaces sont
  comparées à la même empreinte, la carte filtrée par son mipmap, la référence par sa moyenne.

Un pixel n'est comparé que si ses sous-pixels touchent les DEUX surfaces, ni rasants (incidence au-delà de 80° sur
la référence : l'empreinte du pixel s'étire sur plus de 5,8 largeurs), ni trop loin l'un de l'autre : l'écart de
profondeur ramené à la normale de référence, |Δz| · |n·d|, doit rester sous le 99e centile de l'écart MESURÉ entre
les deux surfaces (distance de points du livré au point le plus proche de la référence). Au-delà, ce n'est plus
la même surface (paroi double, trou bouché, pièce absente) : le pixel est compté à part, pas comparé.

Grandeurs : écart angulaire par pixel, médiane, 95e centile, part au-delà de 10° et de 30°, par direction et sur
toutes les directions (chaque pixel pèse la même aire d'image) ; la même mesure SANS la carte (normales du
maillage seul) ; et le gain de la carte (médiane sans − médiane avec : positif = la carte rapproche de la surface).

Un modèle sans référence, sans coordonnées de texture pour sa carte, ou dont la référence ne se recale pas,
rend `mesurable: false` et son motif.

Usage :
    python -m juge_3d.normales LIVRE.glb REFERENCE(.npz|.glb|.ply) [--directions N] [--resolution R] [--sortie J]
"""
from __future__ import annotations

import argparse
import json
import math
import sys
import time
from pathlib import Path
from typing import Any, Callable

import numpy as np

SCHEMA = "aurora.juge-3d.normales.v1"

# Directions de vue réparties sur la sphère (spirale de Fibonacci, `paroi_exterieure.directions_de_vue`).
DIRECTIONS = 24
# Côté de l'image de comparaison, et sous-pixels par côté : l'empreinte commune des deux surfaces.
RESOLUTION = 512
SUR_ECHANTILLONNAGE = 2
# Au-delà de 80° d'incidence, l'empreinte d'un pixel couvre plus de 1/cos 80° = 5,8 largeurs de surface : la
# normale y est une moyenne le long d'une bande, pas la normale d'un point (définition).
INCIDENCE_MAX_DEG = 80.0
# Seuils de lecture demandés pour la mesure (pas des seuils de verdict) : 10° est l'écart sous lequel un reflet
# spéculaire de rugosité moyenne ne se déplace pas d'une largeur de lobe ; 30° retourne l'ombrage d'une facette.
SEUILS_DEG = (10.0, 30.0)
# La profondeur commune des deux surfaces : le 99e centile de l'écart mesuré entre elles (`normales_cuites`).
CENTILE_MEME_SURFACE = 99.0
# Plancher de cet écart : la précision des positions glTF (flottant 32 bits, 2⁻²³ relatif) sur le rayon de l'objet,
# ×4 pour les sommes barycentriques ; deux surfaces confondues ne diffèrent que de cet arrondi.
PRECISION_RELATIVE = 4.0 * 2.0 ** -23
# Codes glTF des enroulements de texture.
REPETER = 10497


# ------------------------------------------------------------------------------------------- lecture

class Livre:
    """Ce qu'un lecteur glTF éclaire : triangles, normales et tangentes de sommets, cartes de normales."""

    def __init__(self, chemin: str | Path):
        import normales_cuites as nc

        self.chemin = str(chemin)
        self.limites: list[str] = []
        gltf, binaire, prims = nc.lire_primitives(chemin)
        if not prims:
            raise ValueError("aucune primitive triangulée")
        sommets, faces, normales, tangentes, uv, carte_face, double = [], [], [], [], [], [], []
        self.cartes: list[dict[str, Any]] = []
        cle_carte: dict[int, int] = {}
        self.sources_tangentes = set()
        decal = 0
        self.repere_reconstruit: dict[str, Any] | None = None
        for p in prims:
            s, f = p["sommets"], p["faces"]
            n = p["normales"]
            if n is None:
                self.limites.append("primitive %d sans NORMAL : normales de faces (glTF : ombrage plat)" % len(faces))
                s = s[f.reshape(-1)]
                f = np.arange(len(s)).reshape(-1, 3)
                fn, _ = nc.normales_de_faces(p["sommets"], p["faces"])
                n = np.repeat(fn, 3, axis=0)
                p = dict(p, uv=None if p["uv"] is None else p["uv"][p["faces"].reshape(-1)], tangentes=None)
            info = p["normal_texture"]
            index_carte = -1
            if info is not None:
                if p["uv"] is None:
                    self.limites.append("primitive avec normalTexture sans TEXCOORD_%d : carte ignorée" % p["jeu_uv"])
                elif (info.get("extensions") or {}).get("KHR_texture_transform"):
                    self.limites.append("normalTexture transformée (KHR_texture_transform) : carte ignorée")
                else:
                    tex = int(info["index"])
                    if tex not in cle_carte:
                        image = nc.image_de_texture(gltf, binaire, tex)
                        echant = gltf["textures"][tex].get("sampler")
                        mode = (REPETER, REPETER)
                        if echant is not None:
                            sm = gltf["samplers"][int(echant)]
                            mode = (int(sm.get("wrapS", REPETER)), int(sm.get("wrapT", REPETER)))
                        cle_carte[tex] = len(self.cartes)
                        self.cartes.append({"texture": tex, "pyramide": _pyramide(image), "enroulement": mode,
                                            "taille": list(image.shape[:2])})
                    index_carte = cle_carte[tex]
                    self.cartes[index_carte].setdefault("echelle", float(info.get("scale", 1.0)))
            t = p["tangentes"]
            if index_carte >= 0:
                if t is None:
                    t, rapport_t = nc.repere_tangent(s, f, p["uv"], n)
                    self.sources_tangentes.add("reconstruit (MikkTSpace approché)")
                    self.repere_reconstruit = rapport_t
                else:
                    self.sources_tangentes.add("TANGENT du fichier")
            if t is None:
                t = np.column_stack([nc._orthogonal(n), np.ones(len(n))])
            sommets.append(s)
            faces.append(f + decal)
            normales.append(n)
            tangentes.append(t)
            uv.append(p["uv"] if p["uv"] is not None else np.full((len(s), 2), np.nan))
            carte_face.append(np.full(len(f), index_carte, dtype=np.int64))
            double.append(np.full(len(f), p["double_face"], dtype=bool))
            decal += len(s)
        self.sommets = np.concatenate(sommets)
        self.faces = np.concatenate(faces)
        self.normales = np.concatenate(normales)
        self.tangentes = np.concatenate(tangentes)
        self.uv = np.concatenate(uv)
        self.carte_face = np.concatenate(carte_face)
        self.double_face = np.concatenate(double)
        self.normales_geo, _ = nc.normales_de_faces(self.sommets, self.faces)


def _pyramide(image: np.ndarray) -> list[np.ndarray]:
    """Mipmap d'une carte de normales : moyenne de surface des valeurs codées (données linéaires, sans sRGB)."""
    import cv2

    niveaux = [image.astype(np.float32) / np.float32(255.0)]
    while min(niveaux[-1].shape[:2]) > 1:
        h, w = niveaux[-1].shape[:2]
        niveaux.append(cv2.resize(niveaux[-1], (max(1, w // 2), max(1, h // 2)), interpolation=cv2.INTER_AREA))
    return niveaux


def charger_reference(reference: Any, livre: Livre) -> tuple[np.ndarray, np.ndarray, dict[str, Any]]:
    """Surface de référence dans le repère du livré : .npz du générateur (recalé), fichier maillé, ou couple
    (sommets, faces) déjà dans le repère."""
    import normales_cuites as nc

    if isinstance(reference, tuple):
        return np.asarray(reference[0], np.float64), np.asarray(reference[1], np.int64), {"source": "tableaux"}
    chemin = Path(reference)
    if chemin.suffix.lower() == ".npz":
        lu = np.load(chemin)
        s, f = lu["vertices"].astype(np.float64), lu["faces"].astype(np.int64)
        pas = float(lu["voxel_size"]) if "voxel_size" in lu else None
        r = nc.recaler(s, f, livre.sommets, livre.faces, pas=pas)
        s = r.pop("sommets")
        r["source"] = str(chemin)
        return s, f, r
    from juge_3d import maillage

    m = maillage.lire(chemin)
    return m.sommets, m.faces, {"source": str(chemin), "transformation": "telle quelle"}


# ------------------------------------------------------------------------------------------- tramage

def tramer_numpy(x: np.ndarray, y: np.ndarray, z: np.ndarray, resolution: int):
    """Face la plus proche et barycentriques de face au centre de chaque pixel (tramage exact de `juge_3d.rendu`)."""
    from juge_3d import rendu

    return rendu._premiere_surface(x, y, z, resolution)


def tramer_sur_carte() -> Callable[..., tuple[np.ndarray, np.ndarray, np.ndarray]]:
    """Même contrat que `tramer_numpy`, par nvdiffrast sur la carte graphique (même convention de pixels : centres
    aux coordonnées entières, ligne 0 en tête)."""
    import nvdiffrast.torch as dr
    import torch

    contexte = dr.RasterizeCudaContext()

    def tramer(x, y, z, resolution):
        n = len(x)
        pos = np.empty((n * 3, 4), dtype=np.float32)
        zmin, zmax = float(z.min()), float(z.max())
        pos[:, 0] = (2.0 * x.reshape(-1) + 1.0) / resolution - 1.0
        pos[:, 1] = (2.0 * y.reshape(-1) + 1.0) / resolution - 1.0
        pos[:, 2] = ((z.reshape(-1) - zmin) / max(zmax - zmin, 1e-12)) * 1.8 - 0.9
        pos[:, 3] = 1.0
        tri = np.arange(n * 3, dtype=np.int32).reshape(-1, 3)
        face = np.full(resolution * resolution, -1, dtype=np.int64)
        l0 = np.zeros(resolution * resolution)
        l1 = np.zeros(resolution * resolution)
        profondeur = np.full(resolution * resolution, np.inf)
        lot = 6_000_000
        for a in range(0, n, lot):
            b = min(n, a + lot)
            p_t = torch.from_numpy(pos[3 * a:3 * b]).cuda()[None]
            t_t = torch.from_numpy(tri[: b - a]).cuda()
            rast, _ = dr.rasterize(contexte, p_t, t_t, resolution=[resolution, resolution])
            r = rast[0].reshape(-1, 4).cpu().numpy().astype(np.float64)
            ids = r[:, 3].astype(np.int64) - 1
            ok = (ids >= 0) & (r[:, 2] < profondeur)
            face[ok] = ids[ok] + a
            l0[ok], l1[ok] = r[ok, 0], r[ok, 1]
            profondeur[ok] = r[ok, 2]
            del p_t, t_t, rast
        torch.cuda.empty_cache()
        return face, l0, l1

    return tramer


# ---------------------------------------------------------------------------------------------- vues

def _repere(direction: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    from paroi_exterieure import _repere as repere

    return repere(direction)


def _jacobien_uv(uv_face: np.ndarray, xs: np.ndarray, ys: np.ndarray) -> np.ndarray:
    """d(u, v)/d(colonne, ligne) de chaque face, constant sur la face en projection orthographique."""
    du = np.stack([uv_face[:, 1] - uv_face[:, 0], uv_face[:, 2] - uv_face[:, 0]], axis=-1)
    ex1, ex2 = xs[:, 1] - xs[:, 0], xs[:, 2] - xs[:, 0]
    ey1, ey2 = ys[:, 1] - ys[:, 0], ys[:, 2] - ys[:, 0]
    det = ex1 * ey2 - ex2 * ey1
    det = np.where(np.abs(det) > 0, det, np.nan)
    inverse = np.stack([np.stack([ey2, -ex2], -1), np.stack([-ey1, ex1], -1)], -2) / det[:, None, None]
    return du @ inverse


def _lire_carte(carte: dict[str, Any], uv: np.ndarray, jac: np.ndarray, sous: int) -> np.ndarray:
    """Valeur filtrée de la carte (0..1) aux UV, au niveau de mipmap de l'empreinte d'un sous-pixel."""
    from juge_3d import rendu

    h, w = carte["taille"]
    echelle = np.array([w, h], dtype=np.float64)[None, :, None]
    empreinte = np.sqrt(((jac * echelle) ** 2).sum(axis=1)).max(axis=1)
    niveau = np.floor(np.log2(np.where(np.isfinite(empreinte) & (empreinte > 0), empreinte, 1.0)))
    niveau = np.clip(niveau, 0, len(carte["pyramide"]) - 1).astype(np.int64)
    sortie = np.empty((len(uv), 3))
    for k in np.unique(niveau):
        sel = niveau == k
        sortie[sel] = rendu._bilineaire(carte["pyramide"][int(k)], uv[sel], carte["enroulement"])[:, :3]
    return sortie


def _normales_livrees(livre: Livre, face: np.ndarray, bary: np.ndarray, regard: np.ndarray, xs: np.ndarray,
                      ys: np.ndarray, sous: int) -> dict[str, np.ndarray]:
    """Normales éclairées par un lecteur aux points (face, barycentriques) : sans carte, avec carte (repère du
    fichier ou reconstruit), avec carte dans le repère des dérivées d'écran."""
    import normales_cuites as nc

    n, t, b = nc.repere_au_point(livre.normales, livre.tangentes, livre.faces, face, bary)
    envers = (livre.normales_geo[face] @ regard) > 0
    sortie = {"sans": n.copy()}
    avec = n.copy()
    derivees = n.copy()
    a_carte = livre.carte_face[face] >= 0
    for i_carte in np.unique(livre.carte_face[face][a_carte]):
        carte = livre.cartes[int(i_carte)]
        sel = np.flatnonzero(livre.carte_face[face] == i_carte)
        coins = livre.faces[face[sel]]
        uv = (bary[sel, :, None] * livre.uv[coins]).sum(axis=1)
        jac = _jacobien_uv(livre.uv[coins], xs[face[sel]], ys[face[sel]])
        valeur = _lire_carte(carte, uv, jac, sous)
        n_ts = nc.decoder(np.clip(valeur * 255.0, 0, 255), carte["echelle"])
        ns, ts, bs = n[sel], t[sel], b[sel]
        m = n_ts[:, 0:1] * ts + n_ts[:, 1:2] * bs + n_ts[:, 2:3] * ns
        avec[sel] = m / np.maximum(np.linalg.norm(m, axis=1, keepdims=True), 1e-300)
        # Repère des dérivées d'écran (three.js sans tangentes) : ∂P/∂u et −∂P/∂v projetées hors de N, ramenées à
        # une échelle commune — ni unitaires ni orthogonales.
        dpdu, dpdv, _ = nc._derivees_uv(livre.sommets, livre.faces[face[sel]], livre.uv)
        tu = np.nan_to_num(dpdu) - (np.nan_to_num(dpdu) * ns).sum(axis=1, keepdims=True) * ns
        bv = -np.nan_to_num(dpdv) + (np.nan_to_num(dpdv) * ns).sum(axis=1, keepdims=True) * ns
        mx = np.maximum(np.maximum((tu * tu).sum(axis=1), (bv * bv).sum(axis=1)), 1e-300) ** -0.5
        m2 = (n_ts[:, 0:1] * tu + n_ts[:, 1:2] * bv) * mx[:, None] + n_ts[:, 2:3] * ns
        derivees[sel] = m2 / np.maximum(np.linalg.norm(m2, axis=1, keepdims=True), 1e-300)
    for cle, valeur in (("avec", avec), ("derivees", derivees)):
        sortie[cle] = valeur
    for valeur in sortie.values():
        valeur[envers] *= -1.0
    sortie["a_carte"] = a_carte
    return sortie


def _blocs(valeur: np.ndarray, r: int, s: int) -> np.ndarray:
    return valeur.reshape(r, s, r, s, *valeur.shape[1:]).swapaxes(1, 2).reshape(r, r, s * s, *valeur.shape[1:])


def _stats(angles: np.ndarray) -> dict[str, Any]:
    if not len(angles):
        return {"pixels": 0, "mediane_deg": None, "p95_deg": None,
                **{"part_au_dela_de_%g_deg" % s: None for s in SEUILS_DEG}}
    q = np.percentile(angles, [50, 95])
    return {"pixels": int(len(angles)), "mediane_deg": round(float(q[0]), 3), "p95_deg": round(float(q[1]), 3),
            **{"part_au_dela_de_%g_deg" % s: round(float((angles > s).mean()), 6) for s in SEUILS_DEG}}


def _angle(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    a = a / np.maximum(np.linalg.norm(a, axis=1, keepdims=True), 1e-300)
    b = b / np.maximum(np.linalg.norm(b, axis=1, keepdims=True), 1e-300)
    return np.degrees(np.arccos(np.clip((a * b).sum(axis=1), -1.0, 1.0)))


def _vue_reference(ref_s: np.ndarray, ref_f: np.ndarray, ref_n: np.ndarray, direction: np.ndarray,
                   cadre: dict[str, Any], tramer) -> dict[str, np.ndarray]:
    droite, haut = _repere(direction)
    r = cadre["resolution"] * cadre["sous"]
    p = ref_s - cadre["centre"]
    x = ((p @ droite) / cadre["rayon"] * 0.5 + 0.5) * r - 0.5
    y = (0.5 - (p @ haut) / cadre["rayon"] * 0.5) * r - 0.5
    z = p @ direction
    face, l0, l1 = tramer(x[ref_f], y[ref_f], z[ref_f], r)
    couvert = face >= 0
    fz = z[ref_f]
    prof = np.full(r * r, np.nan)
    f = face[couvert]
    prof[couvert] = l0[couvert] * fz[f, 0] + l1[couvert] * fz[f, 1] + (1 - l0[couvert] - l1[couvert]) * fz[f, 2]
    n = np.full((r * r, 3), np.nan)
    nn = ref_n[f].astype(np.float64)
    nn = np.where(((nn @ direction) > 0)[:, None], -nn, nn)       # tournée vers la caméra
    n[couvert] = nn
    return {"couvert": couvert, "profondeur": prof, "normale": n}


def _vue_livree(livre: Livre, direction: np.ndarray, cadre: dict[str, Any], tramer) -> dict[str, np.ndarray]:
    droite, haut = _repere(direction)
    r = cadre["resolution"] * cadre["sous"]
    p = livre.sommets - cadre["centre"]
    x = ((p @ droite) / cadre["rayon"] * 0.5 + 0.5) * r - 0.5
    y = (0.5 - (p @ haut) / cadre["rayon"] * 0.5) * r - 0.5
    z = p @ direction
    # Un matériau simple face élimine ses faces vues par l'envers (le lecteur montre ce qui est derrière).
    gardees = np.flatnonzero(livre.double_face | ((livre.normales_geo @ direction) <= 0))
    f_g = livre.faces[gardees]
    face, l0, l1 = tramer(x[f_g], y[f_g], z[f_g], r)
    couvert = face >= 0
    f = gardees[face[couvert]]
    bary = np.column_stack([l0[couvert], l1[couvert], 1 - l0[couvert] - l1[couvert]])
    fz = z[livre.faces[f]]
    prof = np.full(r * r, np.nan)
    prof[couvert] = (bary * fz).sum(axis=1)
    xs, ys = x[livre.faces], y[livre.faces]
    normales = _normales_livrees(livre, f, bary, direction, xs, ys, cadre["sous"])
    sortie = {"couvert": couvert, "profondeur": prof}
    for cle in ("sans", "avec", "derivees"):
        tout = np.full((r * r, 3), np.nan)
        tout[couvert] = normales[cle]
        sortie[cle] = tout
    carte = np.zeros(r * r, dtype=bool)
    carte[couvert] = normales["a_carte"]
    sortie["a_carte"] = carte
    return sortie


def _comparer(vl: dict[str, np.ndarray], vr: dict[str, np.ndarray], direction: np.ndarray,
              cadre: dict[str, Any], epsilon: float) -> dict[str, Any]:
    res, s = cadre["resolution"], cadre["sous"]
    deux = vl["couvert"] & vr["couvert"]
    cos_ref = np.abs(np.nan_to_num(vr["normale"]) @ direction)
    rasant = deux & (cos_ref < math.cos(math.radians(INCIDENCE_MAX_DEG)))
    autre = deux & ~rasant & (np.abs(np.nan_to_num(vl["profondeur"] - vr["profondeur"])) * cos_ref > epsilon)
    bon = deux & ~rasant & ~autre
    b_bon = _blocs(bon, res, s).all(axis=2).reshape(-1)
    b_deux = _blocs(deux, res, s).all(axis=2).reshape(-1)
    b_autre = _blocs(autre, res, s).any(axis=2).reshape(-1)
    b_rasant = _blocs(rasant, res, s).any(axis=2).reshape(-1) & ~b_autre
    ligne: dict[str, Any] = {"direction": [round(float(v), 6) for v in direction],
                             "pixels_aux_deux_surfaces": int(b_deux.sum()),
                             "pixels_compares": int(b_bon.sum()),
                             "part_autre_surface": round(float((b_autre & b_deux).sum()) / max(int(b_deux.sum()), 1), 6),
                             "part_rasante": round(float((b_rasant & b_deux).sum()) / max(int(b_deux.sum()), 1), 6),
                             "pixels_livre_seul": int(_blocs(vl["couvert"] & ~vr["couvert"], res, s).all(axis=2).sum()),
                             "pixels_reference_seule": int(_blocs(vr["couvert"] & ~vl["couvert"], res, s).all(axis=2).sum())}
    ref = _blocs(vr["normale"].reshape(-1, 3), res, s).reshape(res * res, s * s, 3).sum(axis=1)[b_bon]
    angles = {}
    for cle in ("sans", "avec", "derivees"):
        m = _blocs(vl[cle].reshape(-1, 3), res, s).reshape(res * res, s * s, 3).sum(axis=1)[b_bon]
        angles[cle] = _angle(m, ref)
    carte = _blocs(vl["a_carte"], res, s).all(axis=2).reshape(-1)[b_bon]
    avec = _blocs(vl["avec"].reshape(-1, 3), res, s).reshape(res * res, s * s, 3).sum(axis=1)[b_bon]
    der = _blocs(vl["derivees"].reshape(-1, 3), res, s).reshape(res * res, s * s, 3).sum(axis=1)[b_bon]
    angles["repere"] = _angle(avec, der)[carte]
    ligne["_angles"] = angles
    return ligne


def mesurer_plusieurs(livres: dict[str, str | Path], reference: Any, *, directions: int = DIRECTIONS,
                      resolution: int = RESOLUTION, sous: int = SUR_ECHANTILLONNAGE, sur_carte: bool = False,
                      tramer: Callable | None = None, surface: Any = None) -> dict[str, dict[str, Any]]:
    """Mesure plusieurs livraisons du même objet contre une seule référence (rendue une fois par direction).
    Le cadre (centre, rayon) est celui du premier livré : toutes les images ont la même échelle. `surface` : la
    `normales_cuites.SurfaceFine` de la référence déjà construite (elle sert à mesurer l'écart de surface)."""
    import normales_cuites as nc
    from paroi_exterieure import directions_de_vue

    debut = time.monotonic()
    tramer = tramer or (tramer_sur_carte() if sur_carte else tramer_numpy)
    rapports: dict[str, dict[str, Any]] = {}
    modeles: dict[str, Livre] = {}
    for nom, chemin in livres.items():
        rapports[nom] = {"schema": SCHEMA, "fichier": str(chemin), "limites": [], "mesurable": False}
        try:
            modeles[nom] = Livre(chemin)
            rapports[nom]["limites"].extend(modeles[nom].limites)
        except Exception as erreur:  # noqa: BLE001 - un fichier illisible est un échec mesuré
            rapports[nom]["motif"] = "livraison illisible : %s: %s" % (type(erreur).__name__, erreur)
    if not modeles:
        return rapports
    premier = next(iter(modeles.values()))
    if reference is None:
        for nom in modeles:
            rapports[nom]["motif"] = "pas de surface de référence"
        return rapports
    try:
        ref_s, ref_f, recalage = charger_reference(reference, premier)
    except Exception as erreur:  # noqa: BLE001
        for nom in modeles:
            rapports[nom]["motif"] = "référence illisible : %s: %s" % (type(erreur).__name__, erreur)
        return rapports
    if recalage.get("conclu") is False:
        for nom in modeles:
            rapports[nom].update({"motif": recalage["motif"], "recalage": recalage})
        return rapports
    if surface is None:
        surface = nc.SurfaceFine(ref_s, ref_f)
    ref_n = surface.normales
    bas = premier.sommets.min(axis=0)
    haut = premier.sommets.max(axis=0)
    cadre = {"centre": 0.5 * (bas + haut), "rayon": 0.5 * float(np.linalg.norm(haut - bas)) * 1.02,
             "resolution": int(resolution), "sous": int(sous)}
    taille_pixel = 2.0 * cadre["rayon"] / resolution
    ecarts: dict[str, dict[str, Any]] = {}
    for nom, m in modeles.items():
        e = nc.mesurer_ecart(surface, m.sommets, m.faces)
        e["epsilon"] = max(float(np.percentile(e.pop("distances"), CENTILE_MEME_SURFACE)),
                           PRECISION_RELATIVE * cadre["rayon"])
        ecarts[nom] = e
        rapports[nom]["ecart_de_surface"] = {k: round(v, 9) if isinstance(v, float) else v for k, v in e.items()}
    collecte: dict[str, list] = {nom: [] for nom in modeles}
    for d in directions_de_vue(int(directions)):
        vr = _vue_reference(ref_s, ref_f, ref_n, d, cadre, tramer)
        for nom, m in modeles.items():
            vl = _vue_livree(m, d, cadre, tramer)
            collecte[nom].append(_comparer(vl, vr, d, cadre, ecarts[nom]["epsilon"]))
    for nom, m in modeles.items():
        r = rapports[nom]
        lignes = collecte[nom]
        tous = {cle: np.concatenate([l["_angles"][cle] for l in lignes]) for cle in ("sans", "avec", "derivees", "repere")}
        par_direction = []
        for l in lignes:
            a = l.pop("_angles")
            l["sans_carte"] = _stats(a["sans"])
            if m.cartes:
                l["avec_carte"] = _stats(a["avec"])
            par_direction.append(l)
        a_carte = bool(m.cartes)
        r.update({
            "mesurable": bool(len(tous["sans"])),
            "reference": {k: v for k, v in recalage.items()},
            "faces_de_reference": int(len(ref_f)),
            "cadre": {"directions": int(directions), "resolution": int(resolution), "sur_echantillonnage": int(sous),
                      "taille_pixel": round(taille_pixel, 9), "tramage": "carte" if sur_carte else "processeur"},
            "carte_de_normales": ({"presente": True, "cartes": [{"texture": c["texture"], "taille": c["taille"],
                                                                 "echelle": c["echelle"]} for c in m.cartes],
                                   "repere_tangent": sorted(m.sources_tangentes),
                                   "repere_reconstruit": m.repere_reconstruit}
                                  if a_carte else {"presente": False}),
            "sans_carte": _stats(tous["sans"]),
            "par_direction": par_direction,
        })
        if a_carte:
            r["avec_carte"] = _stats(tous["avec"])
            r["avec_carte_repere_des_derivees"] = _stats(tous["derivees"])
            r["ecart_entre_reperes"] = _stats(tous["repere"])
            if r["sans_carte"]["mediane_deg"] is not None:
                r["gain_de_la_carte_deg"] = {
                    "mediane": round(r["sans_carte"]["mediane_deg"] - r["avec_carte"]["mediane_deg"], 3),
                    "p95": round(r["sans_carte"]["p95_deg"] - r["avec_carte"]["p95_deg"], 3)}
        if not r["mesurable"]:
            r["motif"] = "aucun pixel où les deux surfaces se recouvrent"
        r["definitions"] = {
            "ecart": "angle entre la normale livrée (moyenne des %d sous-pixels) et la normale de référence (idem)"
                     % (sous * sous),
            "meme_surface": "|Δprofondeur| · |n_ref · regard| ≤ %g-e centile de l'écart mesuré du livré à la "
                            "référence (%.3g)" % (CENTILE_MEME_SURFACE, ecarts[nom]["epsilon"]),
            "rasant": "incidence sur la référence au-delà de %g°" % INCIDENCE_MAX_DEG,
            "gain_de_la_carte": "médiane sans carte − médiane avec carte : positif, la carte rapproche de la surface",
            "repere_des_derivees": "carte appliquée dans le repère des dérivées d'écran de chaque face (three.js sans "
                                   "tangentes) ; « ecart_entre_reperes » = incertitude due au repère tangent"}
        r["duree_s"] = round(time.monotonic() - debut, 1)
    return rapports


def mesurer(livre: str | Path, reference: Any, **options: Any) -> dict[str, Any]:
    """Mesure une livraison contre sa surface de référence. Rend un dictionnaire sérialisable."""
    return mesurer_plusieurs({"livre": livre}, reference, **options)["livre"]


def main(arguments: list[str] | None = None) -> int:
    lecteur = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    lecteur.add_argument("livre")
    lecteur.add_argument("reference")
    lecteur.add_argument("--directions", type=int, default=DIRECTIONS)
    lecteur.add_argument("--resolution", type=int, default=RESOLUTION)
    lecteur.add_argument("--sur-carte", action="store_true")
    lecteur.add_argument("--sortie", default=None)
    a = lecteur.parse_args(arguments)
    r = mesurer(a.livre, a.reference, directions=a.directions, resolution=a.resolution, sur_carte=a.sur_carte)
    texte = json.dumps(r, ensure_ascii=False, indent=1)
    if a.sortie:
        Path(a.sortie).write_text(texte, encoding="utf-8")
    print(texte if not a.sortie else json.dumps({k: r.get(k) for k in ("mesurable", "motif", "sans_carte",
                                                                        "avec_carte", "gain_de_la_carte_deg")},
                                                ensure_ascii=False, indent=1))
    return 0 if r.get("mesurable") else 1


if __name__ == "__main__":
    sys.exit(main())
