#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Atlas de texture refait à haute résolution (8192 par défaut), rempli, et cartes recuites depuis l'ancien.

Pourquoi : l'atlas livré par TRELLIS.2 (4096²) n'est utilisé qu'à 50 % (personnage du banc 20261128_nuit,
05/12/2026), en 41 681 îlots (la plupart de 1 à 4 faces), et la moitié de sa surface ne sert à rien. Un atlas refait plus
grand et mieux rempli ne crée pas de détail par lui-même : il donne la place où les étapes suivantes (vues
générées, super-résolution, projection) peuvent en écrire, sans que l'échantillonnage de l'atlas l'efface.

Étapes, pour chaque groupe de primitives qui partagent les mêmes images :
1. Dépliage xatlas (`deplier`) de toutes les primitives du groupe dans un seul atlas de `resolution`², marge de
   `MARGE` texels, placement avec rotation des îlots. Les sommets dédoublés aux coutures de l'ancien atlas sont
   d'abord soudés (sinon xatlas garde les anciens îlots), et le maillage est coupé en morceaux de
   `FACES_PAR_MORCEAU` faces que xatlas déplie en parallèle (626 000 faces : moins de 5 min, contre plus de 90).
2. Chaque texel du nouvel atlas est rattaché à sa face et à ses barycentriques ; xatlas garde les faces
   d'origine (il ne fait que dédoubler des sommets), donc le point correspondant dans l'ancien atlas est exact :
   mêmes barycentriques, anciennes UV. Aucune projection, aucun rayon.
3. Couleur de base, métal-rugosité, occlusion, émission : lues dans l'ancienne image en ce point (bilinéaire).
   Carte de normales : décodée dans l'ancien repère tangent, portée en espace objet, recodée dans le nouveau
   repère tangent ; le fichier reçoit les tangentes du nouveau repère (attribut TANGENT), pour que tout lecteur
   reconstruise le même repère.
4. Texels hors des îlots : valeur du texel couvert le plus proche (pas de couture sombre aux mip-maps).

Limites : une primitive skinnée ou à cible de morphose est laissée telle quelle (l'étape vient avant le rig) ;
une texture avec KHR_texture_transform aussi. Le rapport dit tout ce qui n'a pas été refait.

    python -m atlas_8k entree.glb sortie.glb [--resolution 8192] [--rapport r.json]

Un maillage neuf (autre géométrie) se déplie avec `deplier([(sommets, faces, normales)], 8192)` ; la couleur
de l'ancien s'y reporte alors par transfert, pas par ce recuit face à face.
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

SCHEMA = "aurora.atlas-8k.v1"
RESOLUTION = 8192
# Marge entre îlots : 2² texels, et chaque texel libre reçoit la couleur du texel couvert le plus proche : deux
# niveaux de mip-map (8192 → 2048) ne mélangent jamais deux îlots. Avec 8 texels (trois niveaux), les 42 000 îlots
# du personnage de TRELLIS.2 (îlots de 1 à 4 faces autour des arêtes partagées par plus de deux faces) mangent la
# place : densité 1 719 texels/unité au lieu de 2 491 avec 4 (mesuré le 05/12/2026, 626 000 faces).
MARGE = 4
# Texels traités par lot pendant la recuisson (mémoire bornée : ~1 Go de tableaux par lot).
LOT = 1 << 22


def _cartes_du_materiau(m: dict[str, Any]) -> dict[str, dict[str, Any]]:
    pbr = m.get("pbrMetallicRoughness", {})
    sortie = {}
    for nom, info in (("base", pbr.get("baseColorTexture")), ("mr", pbr.get("metallicRoughnessTexture")),
                      ("occlusion", m.get("occlusionTexture")), ("emission", m.get("emissiveTexture")),
                      ("normales", m.get("normalTexture"))):
        if info is not None:
            sortie[nom] = info
    return sortie


def _image(gltf, binaire, source: int) -> np.ndarray:
    from PIL import Image

    Image.MAX_IMAGE_PIXELS = None
    v = gltf["bufferViews"][gltf["images"][source]["bufferView"]]
    d = int(v.get("byteOffset", 0))
    return np.asarray(Image.open(io.BytesIO(bytes(binaire[d:d + int(v["byteLength"])]))))


def _echantillonner(image: np.ndarray, uv: np.ndarray) -> np.ndarray:
    """Lecture bilinéaire (convention glTF, enroulement REPEAT) de `image` aux points `uv`."""
    h, w = image.shape[:2]
    x = np.mod(uv[:, 0], 1.0) * w - 0.5
    y = np.mod(uv[:, 1], 1.0) * h - 0.5
    x0, y0 = np.floor(x).astype(np.int64), np.floor(y).astype(np.int64)
    fx, fy = (x - x0)[:, None], (y - y0)[:, None]
    x0, x1 = np.mod(x0, w), np.mod(x0 + 1, w)
    y0, y1 = np.mod(y0, h), np.mod(y0 + 1, h)
    im = image.reshape(h, w, -1).astype(np.float32)
    return ((im[y0, x0] * (1 - fx) + im[y0, x1] * fx) * (1 - fy)
            + (im[y1, x0] * (1 - fx) + im[y1, x1] * fx) * fy)


def _png(carte: np.ndarray) -> bytes:
    from PIL import Image

    tampon = io.BytesIO()
    mode = {1: "L", 3: "RGB", 4: "RGBA"}[carte.shape[2] if carte.ndim == 3 else 1]
    Image.fromarray(carte if carte.ndim == 2 or carte.shape[2] > 1 else carte[..., 0], mode).save(
        tampon, format="PNG", compress_level=6)
    return tampon.getvalue()


# Faces par morceau donné à xatlas : sa découpe en îlots croît plus vite que le nombre de faces (20 000 faces :
# 1,2 s ; 80 000 : 7,6 s ; 626 000 d'un bloc : plus de 90 min), et xatlas traite les maillages d'un même atlas en
# parallèle. 40 000 faces par morceau : 626 000 faces en 42 s sur 4 cœurs (mesuré le 05/12/2026).
FACES_PAR_MORCEAU = 40_000
# Essais de densité au plus (dichotomie à 1 %).
ESSAIS_MAX = 8


def _souder(sommets: np.ndarray, normales: np.ndarray | None) -> tuple[np.ndarray, np.ndarray]:
    """Sommets confondus (même position, même normale au millième) réunis : l'ancien atlas dédouble chaque sommet
    de ses coutures, et xatlas ne ferait jamais passer un îlot par-dessus. Une arête vive (normales différentes)
    reste une couture. Rend (représentant de chaque sommet soudé, sommet soudé de chaque sommet)."""
    cle = [np.ascontiguousarray(sommets, dtype=np.float32).view(np.int32)]
    if normales is not None:
        cle.append(np.round(np.asarray(normales, np.float64) * 1000.0).astype(np.int32))
    _, representant, soude = np.unique(np.column_stack(cle), axis=0, return_index=True, return_inverse=True)
    return representant, soude.reshape(-1)


def deplier(maillages: list[tuple[np.ndarray, np.ndarray, np.ndarray | None]], resolution: int = RESOLUTION
            ) -> tuple[list[dict[str, np.ndarray]], dict[str, Any]]:
    """Dépliage de plusieurs maillages dans UN atlas carré de `resolution`², densité de texels la plus forte qui
    tienne, marge `MARGE`.

    Entrée : liste de (sommets (n, 3), faces (m, 3), normales (n, 3) ou None).
    Sortie : pour chaque maillage, {"source": (n',) sommet d'entrée de chaque nouveau sommet, "faces": (m, 3)
    nouvelles faces, DANS L'ORDRE des faces d'entrée, "uv": (n', 2) UV glTF dans [0, 1]}, et le rapport du dépliage.
    """
    import xatlas
    from scipy.cluster.vq import kmeans2

    atlas = xatlas.Atlas()
    morceaux: list[tuple[int, np.ndarray, np.ndarray, np.ndarray]] = []
    for im, (s, f, n) in enumerate(maillages):
        f = np.asarray(f, np.int64).reshape(-1, 3)
        representant, soude = _souder(s, n)
        fs = soude[f]
        k = max(1, int(np.ceil(len(f) / FACES_PAR_MORCEAU)))
        if k > 1:
            centres = np.asarray(s, np.float64)[f].mean(axis=1)
            _, etiquette = kmeans2(centres, k, seed=0, minit="++", iter=10)
        else:
            etiquette = np.zeros(len(f), np.int64)
        for e in range(k):
            choisies = np.flatnonzero(etiquette == e)
            if not len(choisies):
                continue
            utilises, locales = np.unique(fs[choisies], return_inverse=True)
            sommets_m = representant[utilises]
            atlas.add_mesh(np.asarray(s, np.float32)[sommets_m], locales.reshape(-1, 3).astype(np.uint32),
                           None if n is None else np.asarray(n, np.float32)[sommets_m])
            morceaux.append((im, choisies, f[choisies], locales.reshape(-1, 3)))

    options_carte = xatlas.ChartOptions()
    options_carte.max_iterations = 1
    options_pack = xatlas.PackOptions()
    options_pack.padding = MARGE
    options_pack.bilinear = True
    options_pack.rotate_charts = True
    options_pack.resolution = int(resolution)
    # xatlas estime la densité (texels par unité de longueur) d'après `resolution`, mais son estimation peut
    # déborder (11 237² pour 8192 demandés sur le personnage) : la densité est corrigée du rapport des côtés, puis
    # resserrée par dichotomie entre la plus forte qui tient dans UN atlas de `resolution` et la plus faible qui n'y
    # tient pas, à 1 % près (chaque essai refait le dépliage : 40 s sur 626 000 faces).
    essais = []
    tpu, retenu, tient_max, deborde_min = 0.0, None, 0.0, np.inf
    for _ in range(ESSAIS_MAX):
        options_pack.texels_per_unit = float(tpu)
        atlas.generate(options_carte, options_pack)
        w, h, nb, tpu_obtenu = int(atlas.width), int(atlas.height), int(atlas.atlas_count), float(atlas.texels_per_unit)
        essais.append({"texels_par_unite": round(tpu_obtenu, 4), "atlas": nb, "largeur": w, "hauteur": h,
                       "utilisation": round(float(atlas.utilization), 4)})
        if nb == 1 and max(w, h) <= resolution:
            if tpu_obtenu > tient_max:
                tient_max = tpu_obtenu
                retenu = [atlas[i] for i in range(atlas.mesh_count)], w, h, len(essais) - 1
        else:
            deborde_min = min(deborde_min, tpu_obtenu)
        if np.isfinite(deborde_min) and tient_max:
            if deborde_min / tient_max < 1.01:
                break
            tpu = 0.5 * (tient_max + deborde_min)
        elif tient_max:
            if max(w, h) >= 0.99 * resolution:
                break
            tpu = tpu_obtenu * resolution / max(w, h) * 0.995
        else:
            tpu = tpu_obtenu * (resolution / max(w, h) * 0.995 if nb == 1 else 0.85)
    if retenu is None:
        raise RuntimeError("xatlas n'a pas tenu dans un atlas de %d : %s" % (resolution, essais))
    sorties_xatlas, w, h, i_retenu = retenu

    par_maillage: list[list[dict[str, np.ndarray]]] = [[] for _ in maillages]
    for (im, choisies, f_entree, locales), (vmap, faces, uv) in zip(morceaux, sorties_xatlas):
        faces = faces.astype(np.int64).reshape(-1, 3)
        # xatlas garde les faces dans l'ordre et ne fait que dédoubler des sommets : chaque coin retrouve son
        # sommet d'entrée.
        if faces.shape != locales.shape or not np.array_equal(vmap.astype(np.int64)[faces], locales):
            raise RuntimeError("xatlas a changé l'ordre ou le nombre des faces")
        source = np.empty(len(vmap), np.int64)
        source[faces.reshape(-1)] = f_entree.reshape(-1)
        # UV de xatlas normalisées sur sa largeur et sa hauteur : ramenées au carré de `resolution`.
        uv = uv.astype(np.float64) * np.array([w, h], np.float64) / float(resolution)
        par_maillage[im].append({"choisies": choisies, "faces": faces, "source": source, "uv": uv})
    resultat = []
    for im, (s, f, _) in enumerate(maillages):
        faces = np.empty((len(np.asarray(f).reshape(-1, 3)), 3), np.int64)
        sources, uvs, decalage = [], [], 0
        for m in par_maillage[im]:
            faces[m["choisies"]] = m["faces"] + decalage
            sources.append(m["source"])
            uvs.append(m["uv"])
            decalage += len(m["source"])
        resultat.append({"source": np.concatenate(sources), "faces": faces, "uv": np.concatenate(uvs)})
    info = essais[i_retenu]
    return resultat, {"iles": int(atlas.chart_count), "morceaux": len(morceaux), "faces_par_morceau": FACES_PAR_MORCEAU,
                      "texels_par_unite": info["texels_par_unite"], "utilisation": info["utilisation"],
                      "cote_occupe_px": max(w, h), "essais": essais}


def densite_ancienne(groupe: list[dict[str, Any]], w: int, h: int) -> float:
    """Densité linéaire de texels (texels par unité de longueur de surface) de l'atlas d'origine :
    √(aire UV × largeur × hauteur / aire de la surface). Une texture répétée compte chaque répétition."""
    a_uv = a_3d = 0.0
    for p in groupe:
        f, uv, s = p["faces"], p["uv"], p["sommets"]
        e1, e2 = uv[f[:, 1]] - uv[f[:, 0]], uv[f[:, 2]] - uv[f[:, 0]]
        a_uv += float(0.5 * np.abs(e1[:, 0] * e2[:, 1] - e1[:, 1] * e2[:, 0]).sum())
        a_3d += float(0.5 * np.linalg.norm(np.cross(s[f[:, 1]] - s[f[:, 0]], s[f[:, 2]] - s[f[:, 0]]), axis=1).sum())
    return float(np.sqrt(a_uv * w * h / max(a_3d, 1e-300)))


def _densites(ancienne: float, tpu: float) -> dict[str, Any]:
    """Densités ancienne et nouvelle : la mesure de ce que le nouvel atlas apporte."""
    return {"ancienne_texels_par_unite": round(ancienne, 4), "nouvelle_texels_par_unite": round(float(tpu), 4),
            "gain_lineaire": round(float(tpu) / max(ancienne, 1e-300), 3)}


def _aire(p: dict[str, Any]) -> float:
    s, f = p["sommets"], p["faces"]
    return float(0.5 * np.linalg.norm(np.cross(s[f[:, 1]] - s[f[:, 0]], s[f[:, 2]] - s[f[:, 0]]), axis=1).sum())


def gltf_image_taille(gltf, binaire, source: int) -> tuple[int, int]:
    """(largeur, hauteur) d'une image du GLB, lue dans son en-tête sans la décoder."""
    from PIL import Image

    Image.MAX_IMAGE_PIXELS = None
    v = gltf["bufferViews"][gltf["images"][source]["bufferView"]]
    d = int(v.get("byteOffset", 0))
    return Image.open(io.BytesIO(bytes(binaire[d:d + int(v["byteLength"])]))).size


def refaire(entree: str | Path, sortie: str | Path, resolution: int = RESOLUTION,
            ) -> dict[str, Any]:
    from monde import glb_lecture
    import normales_cuites as nc

    t0 = time.time()
    gltf, binaire = glb_lecture.lire(entree)
    gltf = json.loads(json.dumps(gltf))
    rapport: dict[str, Any] = {"schema": SCHEMA, "entree": str(entree), "sortie": str(sortie),
                               "resolution": int(resolution), "groupes": [], "laisses": []}
    vues: dict[int, bytes] = {}
    materiaux = gltf.get("materials", [])

    # 1. Primitives texturées, groupées par les images qu'elles lisent.
    groupes: dict[tuple, list[dict[str, Any]]] = {}
    for im, maillage in enumerate(gltf.get("meshes", [])):
        for ip, prim in enumerate(maillage.get("primitives", [])):
            mat = prim.get("material")
            if mat is None or int(prim.get("mode", 4)) != 4:
                continue
            cartes = _cartes_du_materiau(materiaux[mat])
            if not cartes:
                continue
            motif = None
            if prim.get("targets"):
                motif = "cibles de morphose"
            elif any("JOINTS_0" in prim["attributes"] for _ in [0]):
                motif = "primitive skinnée"
            elif any((info.get("extensions") or {}).get("KHR_texture_transform") for info in cartes.values()):
                motif = "KHR_texture_transform"
            elif any(int(info.get("texCoord", 0)) != 0 for info in cartes.values()):
                motif = "cartes sur un autre jeu d'UV que TEXCOORD_0"
            elif "TEXCOORD_0" not in prim["attributes"]:
                motif = "sans UV"
            if motif is None and int(gltf["accessors"][prim["indices"] if "indices" in prim
                                         else prim["attributes"]["POSITION"]]["count"]) < 3:
                # Primitive sans face (le sol vide d'une scène, 06/12/2026) : xatlas refuse un atlas sans maillage.
                motif = "aucune face"
            if motif:
                rapport["laisses"].append({"maillage": im, "primitive": ip, "motif": motif})
                continue
            sources = tuple(sorted({(nom, gltf["textures"][info["index"]]["source"])
                                    for nom, info in cartes.items()}))
            attr = prim["attributes"]
            s = glb_lecture.accesseur(gltf, binaire, attr["POSITION"]).astype(np.float64)
            f = (glb_lecture.accesseur(gltf, binaire, prim["indices"]).astype(np.int64).reshape(-1, 3)
                 if "indices" in prim else np.arange(len(s), dtype=np.int64).reshape(-1, 3))
            n = glb_lecture.accesseur(gltf, binaire, attr["NORMAL"]).astype(np.float64) if "NORMAL" in attr else None
            if n is None:
                n = nc.normales_de_sommets(s, f)
            uv = glb_lecture.accesseur(gltf, binaire, attr["TEXCOORD_0"])[:, :2].astype(np.float64)
            t = glb_lecture.accesseur(gltf, binaire, attr["TANGENT"]).astype(np.float64) if "TANGENT" in attr else None
            groupes.setdefault(sources, []).append({"maillage": im, "primitive": ip, "materiau": mat, "sommets": s,
                                                    "faces": f, "normales": n, "uv": uv, "tangentes": t,
                                                    "cartes": cartes})
    if not groupes:
        rapport["motif"] = "aucune primitive texturée à refaire"
        return rapport

    # Côté de chaque atlas : densité de texels UNIFORME sur tout l'objet. Le groupe de plus grande surface reçoit
    # `resolution`² ; les autres le côté qui donne la même densité (√ du rapport des aires), arrondi à la puissance
    # de deux au-dessus, sans jamais descendre sous le côté de leur ancienne image (aucun détail perdu). Sans cette
    # règle, un intérieur de 9 940 faces et 32 matériaux recevait 32 atlas de 8192² (2,1 milliards de texels, 49 Gio
    # au juge, mesuré le 06/12/2026) pour la densité d'un seul.
    aires = {sources: sum(_aire(p) for p in groupe) for sources, groupe in groupes.items()}
    tailles = {sources: [gltf_image_taille(gltf, binaire, src) for _, src in sources] for sources in groupes}
    anciennes = {sources: densite_ancienne(groupe, max(t[0] for t in tailles[sources]),
                                           max(t[1] for t in tailles[sources]))
                 for sources, groupe in groupes.items()}

    def plafond(sources) -> int:
        return int(max(resolution, max(max(t) for t in tailles[sources])))

    # Borne mesurée, pas forme des UV : un atlas unique de côté c ne dépasse jamais c / √aire texels par unité
    # (utilisation 1). Un groupe dont l'ancienne densité atteint déjà cette borne AU CÔTÉ MAXIMAL (texture RÉPÉTÉE :
    # sol de 500 m aux UV de −125 à 125, 192 texels par unité, 36 au mieux en 4096², extérieur du banc 20261128,
    # 06/12/2026) reste tel quel, et la densité uniforme se répartit entre les autres seulement (le sol ne fixe plus
    # l'échelle). Des UV simplement hors de [0, 1] ne suffisent pas : l'intérieur du même banc a 51 primitives sur 57
    # aux UV centrées sur 0, qui gagnaient ×1,1 à ×2,4 ; écartées sur ce seul critère, l'intérieur ne gagnait rien.
    for sources in [s for s in groupes if anciennes[s] >= plafond(s) / np.sqrt(max(aires[s], 1e-300))]:
        for p in groupes.pop(sources):
            rapport["laisses"].append({"maillage": p["maillage"], "primitive": p["primitive"],
                                       "motif": "texture répétée : %.4g texels par unité, hors d'atteinte d'un "
                                       "atlas unique" % anciennes[sources]})
    cotes = {}
    if groupes:
        aire_max = max(aires[s] for s in groupes) or 1.0
        for sources in groupes:
            ancien = max(max(t) for t in tailles[sources])
            # Côté de la densité uniforme, jamais sous celui qui garde l'ancienne densité (marge √2 pour le
            # remplissage réel de xatlas, ~50 %), jamais au-delà du plafond.
            voulu = max(resolution * np.sqrt(aires[sources] / aire_max),
                        anciennes[sources] * np.sqrt(2.0 * aires[sources]), ancien, 1.0)
            cotes[sources] = int(min(1 << int(np.ceil(np.log2(voulu))), plafond(sources)))
    if not groupes:
        rapport["motif"] = "aucun groupe ne gagnerait en densité"
        return rapport
    rapport["repartition"] = "densité uniforme, plus grand groupe à %d" % resolution

    for sources, groupe in groupes.items():
        rg: dict[str, Any] = {"primitives": [[p["maillage"], p["primitive"]] for p in groupe],
                              "images": {nom: int(src) for nom, src in sources}}
        td = time.time()
        resolution = cotes[sources]
        rg["cote"] = int(resolution)
        nouveaux, info = deplier([(p["sommets"], p["faces"], p["normales"]) for p in groupe], resolution)
        rg["depliage"] = info | {"duree_s": round(time.time() - td, 1)}
        images = {nom: _image(gltf, binaire, src) for nom, src in sources}
        rg["densite"] = _densites(anciennes[sources], info["texels_par_unite"])
        if rg["densite"]["gain_lineaire"] < 1.0:
            # Garde : un atlas refait ne doit jamais avoir moins de texels par mètre que l'ancien.
            for p in groupe:
                rapport["laisses"].append({"maillage": p["maillage"], "primitive": p["primitive"],
                                           "motif": "le nouvel atlas serait moins dense", "densite": rg["densite"]})
            continue
        cibles = {nom: np.zeros((resolution, resolution, im.shape[2] if im.ndim == 3 else 1), np.uint8)
                  for nom, im in images.items()}
        couvert = np.zeros(resolution * resolution, bool)
        a_normales = "normales" in images
        for p, nv in zip(groupe, nouveaux):
            src = nv["source"]
            s_n, n_n = p["sommets"][src], p["normales"][src]
            nv["sommets"], nv["normales"] = s_n, n_n
            # Faces d'origine, alignées sur les nouvelles : chaque coin garde ses anciennes UV et son ancien repère.
            f_old = p["faces"]
            if a_normales:
                t_old = p["tangentes"] if p["tangentes"] is not None else \
                    nc.repere_tangent(p["sommets"], f_old, p["uv"], p["normales"])[0]
                t_new, r_t = nc.repere_tangent(s_n, nv["faces"], nv["uv"], n_n)
                nv["tangentes"] = t_new
                rg.setdefault("tangentes", []).append(r_t)
            texel, face, bary = nc.tramer_uv(nv["uv"], nv["faces"], resolution, resolution)
            couvert[texel] = True
            for debut in range(0, len(texel), LOT):
                sl = slice(debut, debut + LOT)
                tx, fa, ba = texel[sl], face[sl], bary[sl]
                uv_pt = (ba[:, :, None] * p["uv"][f_old[fa]]).sum(axis=1)
                iy, ix = np.divmod(tx, resolution)
                for nom, im in images.items():
                    val = _echantillonner(im, uv_pt)
                    if nom == "normales":
                        n_ts = nc.decoder(val[:, :3])
                        n0, t0_, b0 = nc.repere_au_point(p["normales"], t_old, f_old, fa, ba)
                        n_obj = n_ts[:, :1] * t0_ + n_ts[:, 1:2] * b0 + n_ts[:, 2:3] * n0
                        n1, t1, b1 = nc.repere_au_point(n_n, t_new, nv["faces"], fa, ba)
                        n_new = np.column_stack([(n_obj * t1).sum(1), (n_obj * b1).sum(1), (n_obj * n1).sum(1)])
                        n_new /= np.maximum(np.linalg.norm(n_new, axis=1, keepdims=True), 1e-300)
                        out = nc.coder(n_new)
                        if cibles[nom].shape[2] == 4:
                            out = np.column_stack([out, np.clip(np.rint(val[:, 3]), 0, 255).astype(np.uint8)])
                        cibles[nom][iy, ix] = out
                    else:
                        cibles[nom][iy, ix] = np.clip(np.rint(val), 0, 255).astype(np.uint8).reshape(len(tx), -1)
        couv2 = couvert.reshape(resolution, resolution)
        rg["couverture"] = round(float(couvert.mean()), 4)
        for nom, src in sources:
            carte = nc.dilater(cibles[nom], couv2)
            vues[int(gltf["images"][src]["bufferView"])] = _png(carte)
            gltf["images"][src]["mimeType"] = "image/png"
        # Géométrie : nouveaux accesseurs (sommets dédoublés aux coutures du nouvel atlas).
        for p, nv in zip(groupe, nouveaux):
            prim = gltf["meshes"][p["maillage"]]["primitives"][p["primitive"]]
            attr = prim["attributes"]
            prim["indices"] = nc.ajouter_accesseur(gltf, vues, nv["faces"].reshape(-1), "SCALAR", entier=True)
            attr["POSITION"] = nc.ajouter_accesseur(gltf, vues, nv["sommets"], "VEC3", bornes=True)
            attr["NORMAL"] = nc.ajouter_accesseur(gltf, vues, nv["normales"], "VEC3")
            attr["TEXCOORD_0"] = nc.ajouter_accesseur(gltf, vues, nv["uv"], "VEC2")
            for cle in [k for k in attr if k not in ("POSITION", "NORMAL", "TEXCOORD_0")]:
                if cle == "COLOR_0":
                    brut = glb_lecture.accesseur(gltf, binaire, attr[cle])
                    attr[cle] = nc.ajouter_accesseur(gltf, vues, brut[nv["source"]].astype(np.float32),
                                                     "VEC4" if brut.shape[1] == 4 else "VEC3")
                else:
                    attr.pop(cle)
            if "tangentes" in nv:
                attr["TANGENT"] = nc.ajouter_accesseur(gltf, vues, nv["tangentes"], "VEC4")
        rg["sommets"] = int(sum(len(nv["sommets"]) for nv in nouveaux))
        rg["duree_s"] = round(time.time() - td, 1)
        rapport["groupes"].append(rg)

    Path(sortie).parent.mkdir(parents=True, exist_ok=True)
    nc.ecrire_glb(sortie, gltf, binaire, vues)
    rapport["ecrit"] = True
    rapport["duree_s"] = round(time.time() - t0, 1)
    return rapport


def main(arguments: list[str] | None = None) -> int:
    a = argparse.ArgumentParser(prog="python -m atlas_8k", description=__doc__.split("\n")[0])
    a.add_argument("entree")
    a.add_argument("sortie")
    a.add_argument("--resolution", type=int, default=RESOLUTION)
    a.add_argument("--rapport")
    o = a.parse_args(sys.argv[1:] if arguments is None else arguments)
    r = refaire(o.entree, o.sortie, o.resolution)
    texte = json.dumps(r, ensure_ascii=False, indent=1)
    if o.rapport:
        Path(o.rapport).write_text(texte)
    print(texte)
    return 0 if r.get("ecrit") else 1


if __name__ == "__main__":
    raise SystemExit(main())
