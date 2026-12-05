#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Textures des faces vues par l'envers : la cause des « taches » et « craquelures » des modèles générés.

Constat (05/12/2026, personnage de TRELLIS.2 du banc 20261128_nuit) : la surface générée est une coque mince à
deux feuillets, séparés d'environ 0,03 % de la hauteur du sujet. Par plaques, le feuillet extérieur est orienté
vers l'intérieur : vu du dehors, on voit son envers (16 % des rayons tirés sur la tête). La cuisson de TRELLIS
lit la couleur du côté où pointe la normale ; ces plaques portent donc la couleur de l'intérieur de la coque,
lisse et plus pâle. Un afficheur qui élimine les faces arrière (glTF `doubleSided: false`) montre le feuillet
intérieur, correctement orienté et correctement coloré ; un afficheur qui ne les élimine pas (`doubleSided:
true`, ou le rendu du juge) montre les plaques : des taches aux bords francs sur la peau, la fourrure, le tissu.

Réparation, sans seuil propre à un sujet :
1. Chaque face est observée depuis des directions réparties uniformément sur la sphère (spirale de Fibonacci),
   en vue orthographique, sans éliminer les faces arrière. Une face est « retournée » si elle est vue plus
   souvent par son envers que par son endroit (majorité des pixels où elle est la première surface).
2. Pour chaque face retournée, dans la direction où elle est le plus vue par l'envers, on rend la scène en
   éliminant les faces arrière (ce que montre un afficheur conforme) : sous chaque texel de la face retournée,
   la surface visible est le feuillet voisin, correctement orienté. Le texel reçoit la valeur de chaque carte
   de ce feuillet (couleur de base, métal-rugosité-occlusion) au point correspondant.
3. Le feuillet voisin n'est accepté que s'il est à moins de deux empreintes de texel de la face retournée,
   le long du regard (les deux feuillets ne sont alors pas séparés par l'atlas : c'est la même surface vue des
   deux côtés). Au-delà, c'est une autre surface et le texel est laissé tel quel (compté dans le rapport).
   Un pelage de profondeur par face, essayé le 05/12, n'accepte que 6 % des texels : les faces générées sont
   plus petites qu'un pixel de vue, et la « première couche » d'un pixel est rarement la face du texel.

La carte de normales n'est pas copiée : ses vecteurs sont exprimés dans le repère tangent de chaque face, que
le retournement inverse ; elle est laissée telle quelle (rapport : `normales_non_copiees`).

Le résultat s'affiche de la même façon avec ou sans élimination des faces arrière.
"""
from __future__ import annotations

import argparse
import io
import json
import sys
import time
from pathlib import Path
from typing import Any

import numpy as np

SCHEMA = "aurora.faces-retournees.v1"
# Directions d'observation : 64 points de la spirale de Fibonacci couvrent la sphère avec un écart angulaire
# moyen d'environ 25° (4π / 64 sr par direction) : toute face visible de l'extérieur l'est de plusieurs.
DIRECTIONS = 64
# Deux empreintes de texel : une pour l'échantillonnage du texel, une pour celui du pixel de rendu.
EMPREINTES = 2.0


def _fibonacci(n: int) -> np.ndarray:
    i = np.arange(n) + 0.5
    phi = np.arccos(1.0 - 2.0 * i / n)
    theta = np.pi * (1.0 + 5.0 ** 0.5) * i
    return np.stack([np.cos(theta) * np.sin(phi), np.cos(phi), np.sin(theta) * np.sin(phi)], axis=1)


def _repere(direction: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(regard, droite, haut) d'une caméra placée dans `direction` et regardant le centre."""
    regard = -direction / np.linalg.norm(direction)
    aide = np.array([0.0, 1.0, 0.0]) if abs(regard[1]) < 0.9 else np.array([1.0, 0.0, 0.0])
    droite = np.cross(aide, regard)
    droite /= np.linalg.norm(droite)
    haut = np.cross(regard, droite)
    return regard, droite, haut


def _vue(modele, normales: np.ndarray, axes, resolution: int, eliminer_arriere: bool):
    """Première surface par pixel (orthographique). Rend face, l0, l1, profondeur, et l'application point → pixel."""
    from juge_3d import rendu

    regard, droite, haut = axes
    centre, rayon = modele.centre(), modele.rayon()
    rel = modele.sommets - centre
    u, v, p = rel @ droite, rel @ haut, rel @ regard
    echelle = (resolution - 1) / (2.0 * rayon)

    def vers_pixel(uu, vv):
        return (uu + rayon) * echelle, (rayon - vv) * echelle

    x, y = vers_pixel(u, v)
    garder = None
    if eliminer_arriere:
        endroit = normales @ regard < 0.0

        def garder(face, l0, l1):
            return endroit[face]
    f, l0, l1 = rendu._premiere_surface(x[modele.faces], y[modele.faces], p[modele.faces], resolution, garder)
    prof = np.full(f.shape, np.inf)
    ok = f >= 0
    c = modele.faces[f[ok]]
    a, b = l0[ok], l1[ok]
    prof[ok] = a * p[c[:, 0]] + b * p[c[:, 1]] + (1 - a - b) * p[c[:, 2]]
    return f, l0, l1, prof, vers_pixel, echelle


def _cartes(gltf: dict[str, Any]) -> dict[int, set[int]]:
    """Images à corriger par matériau : couleur de base et métal-rugosité (l'occlusion partage souvent cette
    dernière). La carte de normales est exclue (repère tangent)."""
    sortie: dict[int, set[int]] = {}
    for i, m in enumerate(gltf.get("materials", [])):
        pbr = m.get("pbrMetallicRoughness", {})
        images = set()
        for cle in ("baseColorTexture", "metallicRoughnessTexture"):
            t = pbr.get(cle)
            if t is not None:
                src = gltf["textures"][t["index"]].get("source")
                if src is not None:
                    images.add(int(src))
        occ = m.get("occlusionTexture")
        if occ is not None:
            src = gltf["textures"][occ["index"]].get("source")
            if src is not None:
                images.add(int(src))
        sortie[i] = images
    return sortie


def _image(gltf, binaire, source: int) -> np.ndarray | None:
    from PIL import Image

    im = gltf["images"][source]
    bv = im.get("bufferView")
    if bv is None:
        return None
    v = gltf["bufferViews"][bv]
    d = int(v.get("byteOffset", 0))
    return np.array(Image.open(io.BytesIO(binaire[d:d + int(v["byteLength"])])))


def _lab_srgb(octets: np.ndarray) -> np.ndarray:
    import texture_reference_hd as hd

    return hd._lab(hd._srgb_vers_lineaire(octets[..., :3] / 255.0))


def reparer(entree: str | Path, sortie: str | Path | None, resolution: int | None = None) -> dict[str, Any]:
    """Répare et écrit `sortie` ; sans `sortie`, mesure seulement (instrument du juge `juge_3d.envers`)."""
    from juge_3d import rendu
    from monde import glb_lecture
    from normales_cuites import ecrire_glb
    from PIL import Image

    t0 = time.time()
    modele = rendu.charger(entree)
    gltf, binaire = glb_lecture.lire(entree)
    rapport: dict[str, Any] = {"schema": SCHEMA, "entree": str(entree), "sortie": str(sortie), "pannes": []}
    s = modele.sommets
    tri = s[modele.faces]
    n = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    aire2 = np.linalg.norm(n, axis=1)
    n = n / np.maximum(aire2, 1e-300)[:, None]

    # Densité de texels médiane de la couleur de base : fixe la résolution des vues (au moins un pixel par
    # texel) et l'empreinte du texel pour le critère de feuillet.
    cles = sorted({m.image for m in modele.materiaux if m.image is not None})
    if not cles:
        rapport["pannes"].append("aucune texture de couleur de base")
        return rapport
    import texture_reference_hd as hd

    densites = [hd._texels(modele, c)["densite"] for c in cles]
    densite = float(np.median(np.concatenate(densites)))
    rayon = modele.rayon()
    if resolution is None:
        resolution = int(min(8192, 2 ** np.ceil(np.log2(2.0 * rayon * densite))))
    rapport["resolution_des_vues"] = resolution
    rapport["densite_texels_mediane"] = round(densite, 3)

    # 1. Observation : endroit / envers par face, et meilleure direction d'envers.
    directions = _fibonacci(DIRECTIONS)
    endroit = np.zeros(len(modele.faces), np.int64)
    envers = np.zeros(len(modele.faces), np.int64)
    meilleure = np.full(len(modele.faces), -1, np.int64)
    meilleur_compte = np.zeros(len(modele.faces), np.int64)
    for k, d in enumerate(directions):
        axes = _repere(d)
        f, _, _, _, _, _ = _vue(modele, n, axes, resolution, False)
        f = f[f >= 0]
        dos = n[f] @ axes[0] > 0.0
        ce = np.bincount(f[~dos], minlength=len(n))
        cd = np.bincount(f[dos], minlength=len(n))
        endroit += ce
        envers += cd
        mieux = cd > meilleur_compte
        meilleur_compte[mieux] = cd[mieux]
        meilleure[mieux] = k
    vues = (endroit + envers) > 0
    retournee = envers > endroit
    aire = 0.5 * aire2
    rapport["faces"] = int(len(n))
    rapport["part_aire_vue"] = round(float(aire[vues].sum() / aire.sum()), 6)
    rapport["part_aire_vue_retournee"] = round(float(aire[retournee].sum() / max(aire[vues].sum(), 1e-300)), 6)
    rapport["faces_retournees"] = int(retournee.sum())
    if not retournee.any():
        rapport["motif"] = "aucune face vue par l'envers : rien à réparer"
        return rapport

    # 2. Texels des faces retournées et leur feuillet voisin.
    cartes = _cartes(gltf)
    images: dict[int, np.ndarray] = {}
    for srcs in cartes.values():
        for src in srcs:
            if src not in images:
                im = _image(gltf, binaire, src)
                if im is not None:
                    images[src] = im
    # Lecture dans les cartes d'origine, écriture dans des copies : l'ordre de réparation ne change rien.
    originales = {k: v.copy() for k, v in images.items()}
    mat_face = modele.materiau_piece[modele.piece]
    uv = modele.uv
    modifies: dict[int, int] = {}
    ecarts_couleur: list[np.ndarray] = []
    acceptes = rejetes = 0
    ecarts = []
    for cle in cles:
        tx = hd._texels(modele, cle)
        if tx is None:
            continue
        sel = retournee[tx["face"]]
        if not sel.any():
            continue
        texel, face, point = tx["texel"][sel], tx["face"][sel], tx["point"][sel]
        empreinte = EMPREINTES / np.maximum(tx["densite"][sel], 1e-12)
        h, w = tx["forme"]
        for k in np.unique(meilleure[face]):
            if k < 0:
                continue
            ici = meilleure[face] == k
            axes = _repere(directions[k])
            f, l0, l1, prof, vers_pixel, _ = _vue(modele, n, axes, resolution, True)
            rel = point[ici] - modele.centre()
            px, py = vers_pixel(rel @ axes[1], rel @ axes[2])
            xi = np.clip(np.rint(px).astype(np.int64), 0, resolution - 1)
            yi = np.clip(np.rint(py).astype(np.int64), 0, resolution - 1)
            pix = yi * resolution + xi
            fv = f[pix]
            p_texel = rel @ axes[0]
            ecart = prof[pix] - p_texel
            ok = (fv >= 0) & (np.abs(ecart) <= empreinte[ici])
            ecarts.append(ecart[fv >= 0])
            acceptes += int(ok.sum())
            rejetes += int((~ok).sum())
            if not ok.any():
                continue
            fv, a, b = fv[ok], l0[pix][ok], l1[pix][ok]
            c = modele.faces[fv]
            uvv = a[:, None] * uv[c[:, 0]] + b[:, None] * uv[c[:, 1]] + (1 - a - b)[:, None] * uv[c[:, 2]]
            t_dest = texel[ici][ok]
            m_dest = mat_face[face[ici][ok]]
            m_src = mat_face[fv]
            for src_img in set().union(*(cartes.get(int(m), set()) for m in np.unique(m_dest))):
                if src_img not in images:
                    continue
                im = originales[src_img]
                hh, ww = im.shape[:2]
                # Une carte n'est copiée qu'entre matériaux qui l'utilisent tous deux.
                garde = np.array([src_img in cartes.get(int(ms), set()) and src_img in cartes.get(int(md), set())
                                  for ms, md in zip(m_src, m_dest)]) if len(m_src) else np.zeros(0, bool)
                if not garde.any():
                    continue
                xs = np.clip((uvv[garde, 0] * ww).astype(np.int64), 0, ww - 1)
                ys = np.clip((uvv[garde, 1] * hh).astype(np.int64), 0, hh - 1)
                valeurs = im[ys, xs].copy()
                dy, dx = np.divmod(t_dest[garde], w)
                # Les cartes de même UV ont la même taille que la couleur de base dans les modèles générés ;
                # sinon, la position est remise à l'échelle.
                if (hh, ww) != (h, w):
                    dx = np.clip(((dx + 0.5) / w * ww).astype(np.int64), 0, ww - 1)
                    dy = np.clip(((dy + 0.5) / h * hh).astype(np.int64), 0, hh - 1)
                im_cible = images[src_img]
                if src_img == cle:
                    ecarts_couleur.append(np.linalg.norm(_lab_srgb(im_cible[dy, dx]) - _lab_srgb(valeurs), axis=-1))
                im_cible[dy, dx] = valeurs
                modifies[src_img] = modifies.get(src_img, 0) + int(garde.sum())
    rapport["texels_acceptes"] = acceptes
    rapport["texels_sans_feuillet_voisin"] = rejetes
    if ecarts:
        e = np.abs(np.concatenate(ecarts))
        rapport["ecart_au_feuillet_voisin_en_empreintes"] = {
            "mediane": round(float(np.median(e) * densite), 4), "p95": round(float(np.percentile(e, 95) * densite), 4)}
    rapport["texels_modifies_par_image"] = {str(k): v for k, v in modifies.items()}
    if ecarts_couleur:
        e = np.concatenate(ecarts_couleur)
        # Écart de couleur entre ce que montre la face retournée et l'autre côté de la coque : le contraste des
        # taches. 2,3 ΔE CIE76 : la différence juste perceptible (Sharma, Digital Color Imaging Handbook, 2003).
        rapport["ecart_couleur_delta_e"] = {"mediane": round(float(np.median(e)), 3),
                                            "p95": round(float(np.percentile(e, 95)), 3),
                                            "part_perceptible": round(float((e > 2.3).mean()), 4)}
    if sortie is None:
        rapport["duree_s"] = round(time.time() - t0, 1)
        return rapport
    rapport["normales_non_copiees"] = True
    vues_gltf = {}
    for src, nb in modifies.items():
        if not nb:
            continue
        tampon = io.BytesIO()
        Image.fromarray(images[src]).save(tampon, format="PNG", compress_level=6)
        gltf["images"][src]["mimeType"] = "image/png"
        vues_gltf[int(gltf["images"][src]["bufferView"])] = tampon.getvalue()
    if vues_gltf:
        Path(sortie).parent.mkdir(parents=True, exist_ok=True)
        ecrire_glb(sortie, gltf, binaire, vues_gltf)
        rapport["ecrit"] = True
    rapport["duree_s"] = round(time.time() - t0, 1)
    return rapport


def main(arguments: list[str] | None = None) -> int:
    a = argparse.ArgumentParser(prog="python -m faces_retournees", description=__doc__.split("\n")[0])
    a.add_argument("entree")
    a.add_argument("sortie", nargs="?", default=None, help="sans sortie : mesure seulement")
    a.add_argument("--resolution", type=int, default=None)
    a.add_argument("--rapport")
    o = a.parse_args(sys.argv[1:] if arguments is None else arguments)
    r = reparer(o.entree, o.sortie, o.resolution)
    texte = json.dumps(r, ensure_ascii=False, indent=1)
    if o.rapport:
        Path(o.rapport).write_text(texte)
    print(texte)
    return 0 if not r["pannes"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
