#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Relief fin cuit dans la carte de normales depuis les vues de référence, et son juge indépendant.

Pourquoi. La carte de normales d'une livraison porte au mieux la surface décodée du générateur (`normales_cuites` :
au 1/1536 de la taille, soit ~1 mm sur un personnage de 1,7 m), au pire un relief inventé depuis la couleur. La vue
de référence montre davantage : plis de tissu, coutures, pores, gravures. Un estimateur de normales par image
(`normales_estimees`) lit ce relief ; ce module le reporte sur la surface sans rien décider par sujet.

La loi, pour chaque texel de la carte de normales :

1. **Où la vue le voit** — caméra du juge de fidélité, rendu du modèle dans le cadre de la vue, recalage affine puis
   flux dense (`texture_reference_hd`) : chaque texel visible a son pixel dans la vue. Une vue sans structure
   partagée avec le modèle au-delà du hasard est écartée (même règle que pour la couleur).
2. **Seulement le détail plus fin que la carte** — la normale estimée e est passée au filtre gaussien du cadre de
   rendu (ē) ; l'écart-type σ coupe à −3 dB la longueur d'onde que la carte actuelle résout réellement (deux
   périodes de sa densité effective, mesurée par ses octaves : `juge_3d.texture._octaves`), σ = 0,1325 λ. Le
   détail est la rotation qui mène ē à e : il est appliqué à la normale actuelle n par la rotation minimale qui
   mène ē sur n (n' = R(ē→n) e). Les octaves grossières, où l'estimateur se trompe d'orientation d'ensemble,
   restent donc celles du modèle ; là où e = ē, n' = n.
3. **Poids** — visible (test de profondeur), vu de face (cos θ), plus fin que la carte (densité de la vue sur la
   surface ∝ cos θ, contre la densité effective de la carte ; rampe d'une octave), loin du bord de la silhouette
   (au-delà du résidu de recalage), et cohérent : l'angle entre ē et n doit rester sous la médiane + 3 écarts
   robustes (rampe jusqu'à 6), sinon l'estimateur ne voit pas la même surface (reflet, ombre portée, recalage).
4. **Plusieurs vues** — contributions moyennées par leurs poids, mélange avec n par le poids total borné à 1.

Le juge (`juger`) n'est pas l'estimateur qui a cuit : il mesure, avec un estimateur d'une autre famille (MoGe-2
contre Marigold), dans chaque vue, l'accord du DÉTAIL de la normale livrée (écart à la normale interpolée du
maillage) avec le détail estimé, et l'angle médian. `affiner` n'adopte la carte cuite que si l'accord du détail
monte sans que l'angle médian monte.

    python -m relief_depuis_vues LIVRE.glb SORTIE.glb --vue reference.png [--vue …] [--rapport r.json]
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any, Callable

import numpy as np

SCHEMA = "aurora.relief-depuis-vues.v1"
# Gaussienne à −3 dB à la longueur d'onde λ : exp(−2π²σ²/λ²) = 1/√2 → σ = λ √(ln √2 / (2π²)).
SIGMA_PAR_LONGUEUR = float(np.sqrt(np.log(np.sqrt(2.0)) / (2.0 * np.pi ** 2)))
SIGMA_CONCORDANCE = (3.0, 6.0)
ROBUSTE = 1.4826
EMPREINTES_PROFONDEUR = 1.5
LOT = 1 << 21
METHODE_CUISSON, METHODE_JUGE = "marigold", "moge"


# --------------------------------------------------------------------------------------------- outils

def _unitaire(v: np.ndarray) -> np.ndarray:
    return v / np.maximum(np.linalg.norm(v, axis=-1, keepdims=True), 1e-300)


def tourner(v: np.ndarray, a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """Applique à v la rotation minimale qui mène a sur b (vecteurs unitaires, par ligne)."""
    c = (a * b).sum(axis=1, keepdims=True)
    k = np.cross(a, b)
    kv = (k * v).sum(axis=1, keepdims=True)
    sortie = v * c + np.cross(k, v) + k * kv / np.maximum(1.0 + c, 1e-9)
    # a et b opposés : rotation de π autour d'un axe orthogonal à a.
    oppose = (c[:, 0] < -1.0 + 1e-9)
    if oppose.any():
        from normales_cuites import _orthogonal

        axe = _orthogonal(a[oppose])
        vv = v[oppose]
        sortie[oppose] = 2.0 * (axe * vv).sum(axis=1, keepdims=True) * axe - vv
    return sortie


def _bilineaire(image: np.ndarray, x: np.ndarray, y: np.ndarray) -> np.ndarray:
    from texture_reference_hd import _bilineaire as b

    return b(image, x, y)


# ------------------------------------------------------------------------------------- texels et repères

def groupes_de_materiaux(livre: str | Path) -> tuple[dict, bytes, list[dict[str, Any]]]:
    """Primitives (repère monde) regroupées par matériau, avec la carte de normales actuelle si elle existe."""
    import normales_cuites as nc

    gltf, binaire, prims = nc.lire_primitives(livre)
    groupes = []
    for materiau in sorted({p["materiau"] for p in prims if p["materiau"] is not None}):
        groupe = [p for p in prims if p["materiau"] == materiau]
        g: dict[str, Any] = {"materiau": int(materiau), "primitives": groupe}
        if any(p["uv"] is None for p in groupe):
            g["motif"] = "primitive sans coordonnées de texture"
            groupes.append(g)
            continue
        info = groupe[0]["normal_texture"]
        carte = None
        if info is not None:
            carte = nc.image_de_texture(gltf, binaire, int(info["index"]))
            g["echelle"] = float(info.get("scale", 1.0))
        else:
            base = gltf["materials"][materiau].get("pbrMetallicRoughness", {}).get("baseColorTexture")
            if base is None:
                g["motif"] = "ni carte de normales ni couleur de base texturée : aucun atlas"
                groupes.append(g)
                continue
            cote = nc.image_de_texture(gltf, binaire, int(base["index"])).shape[0]
            carte = np.empty((cote, cote, 3), np.uint8)
            carte[:] = nc.NEUTRE
            g["echelle"] = 1.0
        s = np.concatenate([p["sommets"] for p in groupe])
        d = np.cumsum([0] + [len(p["sommets"]) for p in groupe])
        f = np.concatenate([p["faces"] + d[i] for i, p in enumerate(groupe)])
        uv = np.concatenate([p["uv"] for p in groupe])
        n = np.concatenate([p["normales"] if p["normales"] is not None else nc.normales_de_sommets(p["sommets"], p["faces"])
                            for p in groupe])
        if all(p["tangentes"] is not None for p in groupe):
            t = np.concatenate([p["tangentes"] for p in groupe])
            g["repere"] = "TANGENT du fichier"
        else:
            t, _ = nc.repere_tangent(s, f, uv, _unitaire(n))
            g["repere"] = "reconstruit (MikkTSpace approché) : écrit dans le fichier"
        g.update(sommets=s, faces=f, uv=uv, normales=_unitaire(n), tangentes=t, decalages=d, carte=carte,
                 carte_d_origine=info is not None)
        groupes.append(g)
    return gltf, binaire, groupes


def texels(g: dict[str, Any]) -> dict[str, Any]:
    """Texels couverts de la carte du groupe : point, repère tangent, normale livrée (carte décodée), densité."""
    import normales_cuites as nc

    h, w = g["carte"].shape[:2]
    texel, face, bary = nc.tramer_uv(g["uv"], g["faces"], w, h)
    s, f = g["sommets"], g["faces"]
    coins = f[face]
    point = (bary[:, :, None] * s[coins]).sum(axis=1)
    n, t, b = nc.repere_au_point(g["normales"], g["tangentes"], f, face, bary)
    n_ts = nc.decoder(g["carte"].reshape(-1, 3)[texel], g.get("echelle", 1.0))
    livree = _unitaire(n_ts[:, :1] * t + n_ts[:, 1:2] * b + n_ts[:, 2:3] * n)
    uvt = g["uv"][coins] * np.array([w, h])
    e1, e2 = uvt[:, 1] - uvt[:, 0], uvt[:, 2] - uvt[:, 0]
    aire_uv = 0.5 * np.abs(e1[:, 0] * e2[:, 1] - e1[:, 1] * e2[:, 0])
    aire_3d = 0.5 * np.linalg.norm(np.cross(s[coins[:, 1]] - s[coins[:, 0]], s[coins[:, 2]] - s[coins[:, 0]]), axis=1)
    densite = np.sqrt(aire_uv / np.maximum(aire_3d, 1e-300))
    return {"texel": texel, "face": face, "point": point, "n": n, "t": t, "b": b, "livree": livree,
            "densite": densite, "forme": (h, w)}


def facteur_effectif(g: dict[str, Any], tx: dict[str, Any]) -> tuple[float | None, dict[str, Any]]:
    """Facteur entre la densité nominale de la carte et sa résolution réelle (octave médiane de sa variance, comme
    `texture_reference_hd._densite_effective` pour la couleur). Une carte neutre (aucune variance) n'a aucune
    résolution : tout détail de la vue y est plus fin."""
    from juge_3d import texture as tex

    h, w = tx["forme"]
    utilise = np.zeros(h * w, bool)
    utilise[tx["texel"]] = True
    carte = g["carte"].astype(np.float32) / 255.0 * 2.0 - 1.0
    o = tex._octaves(carte, utilise.reshape(h, w))
    lo = o.get("longueur_d_onde_mediane_texels")
    if not lo:
        return None, {k: v for k, v in o.items() if not k.startswith("_")}
    return float(lo) / 2.0, {k: v for k, v in o.items() if not k.startswith("_")}


def longueur_resolue(g: dict[str, Any], tx: dict[str, Any], facteur: float | None) -> dict[str, float]:
    """Plus courte longueur d'onde que le modèle montre déjà : la plus fine de celle du maillage (deux arêtes
    médianes, Nyquist) et de celle de la carte de normales (deux périodes de sa densité effective médiane). Une
    carte neutre ou sans variance ne résout rien : le maillage seul fixe l'échelle."""
    s, f = g["sommets"], g["faces"]
    aretes = np.linalg.norm(s[f] - s[np.roll(f, 1, axis=1)], axis=2).ravel()
    maillage = 2.0 * float(np.median(aretes))
    carte = 2.0 / float(np.median(tx["densite"] / facteur)) if facteur else float("inf")
    return {"maillage": maillage, "carte": carte, "retenue": min(maillage, carte)}


# ------------------------------------------------------------------------------------------- les vues

def preparer_vue(modele, vue, estimateur: Callable[[np.ndarray], dict[str, Any]]) -> dict[str, Any]:
    """Caméra, rendu dans le cadre, recalage, normales estimées portées dans le cadre du rendu (repère monde)."""
    import cv2
    from scipy import ndimage

    import texture_reference_hd as thd

    image = thd._lire_rgba(vue.image)
    r: dict[str, Any] = {"nom": vue.nom}
    if vue.camera is None:
        vue.camera, r["camera_du_juge"] = thd._camera_du_juge(modele, image)
    if vue.camera is None:
        r["panne"] = "caméra introuvable"
        return r
    r["camera"] = vue.camera
    alpha = image[..., 3] / 255.0
    ref_lin = thd._srgb_vers_lineaire(image[..., :3] / 255.0)
    rv = thd._rendre_dans_la_vue(modele, vue.camera, alpha.shape, alpha)
    rc = thd._recaler(rv, ref_lin, alpha)
    r["recalage"] = rc["rapport"]
    if not rc["rapport"]["structure_partagee"]:
        r["panne"] = "aucune structure partagée avec le modèle après recalage : vue écartée"
        return r
    est = estimateur(image)
    if not est.get("ok"):
        r["panne"] = "estimation des normales : %s" % est.get("motif")
        return r
    regard, droite, haut = rv["axes"]
    e = est["normales"].astype(np.float64)
    e_monde = e[..., :1] * droite + e[..., 1:2] * haut - e[..., 2:3] * regard
    sx, sy = rc["sx"].astype(np.float32), rc["sy"].astype(np.float32)
    porte = np.stack([cv2.remap(np.ascontiguousarray(e_monde[..., i], np.float32), sx, sy, cv2.INTER_LINEAR,
                                borderMode=cv2.BORDER_CONSTANT, borderValue=0.0) for i in range(3)], axis=2)
    valide = cv2.remap(est["valide"].astype(np.float32), sx, sy, cv2.INTER_LINEAR,
                       borderMode=cv2.BORDER_CONSTANT, borderValue=0.0) > 0.99
    valide &= rv["couvert"] & (np.linalg.norm(porte, axis=2) > 0.5)
    residu = max(float(rc["rapport"]["flux_px"].get("p95", 0.0) if isinstance(rc["rapport"]["flux_px"], dict)
                       else 0.0), 1.5)
    bord = ndimage.distance_transform_edt(rv["couvert"])
    r.update(rv=rv, normales=_unitaire(porte.astype(np.float64)), valide=valide,
             poids_bord=np.clip((bord - residu) / residu, 0.0, 1.0), methode=est.get("methode"))
    return r


def _filtre(pv: dict[str, Any], sigma: float) -> np.ndarray:
    """ē : normales estimées passées au filtre gaussien σ (pixels du cadre), convolution normalisée par la
    validité, renormalisées."""
    from scipy import ndimage

    cle = ("filtre", round(float(sigma), 3))
    if cle not in pv:
        m = pv["valide"].astype(np.float64)
        num = np.stack([ndimage.gaussian_filter(pv["normales"][..., i] * m, sigma) for i in range(3)], axis=2)
        den = ndimage.gaussian_filter(m, sigma)[..., None]
        pv[cle] = _unitaire(num / np.maximum(den, 1e-9))
    return pv[cle]


def regarder(pv: dict[str, Any], point: np.ndarray, normale: np.ndarray) -> dict[str, np.ndarray]:
    """Pixel du cadre, cos θ et visibilité de chaque point (test de profondeur à 1,5 empreinte de pixel)."""
    import texture_reference_hd as thd

    rv = pv["rv"]
    u, v, p = thd._projeter_points(point, rv["centre"], rv["rayon"], rv["axes"], rv["distance_relative"])
    x, y = rv["vers_pixel"](u, v)
    hh, ww = rv["couvert"].shape
    dedans = (x >= 0) & (x <= ww - 1) & (y >= 0) & (y <= hh - 1)
    xi = np.clip(np.rint(x).astype(np.int64), 0, ww - 1)
    yi = np.clip(np.rint(y).astype(np.int64), 0, hh - 1)
    regard_ = rv["axes"][0]
    if rv["distance_relative"] is None:
        vers_cam = np.broadcast_to(-regard_, normale.shape)
    else:
        oeil = rv["centre"] - float(rv["distance_relative"]) * rv["rayon"] * regard_
        vers_cam = _unitaire(oeil - point)
    cos = np.einsum("ij,ij->i", normale, vers_cam)
    tol = EMPREINTES_PROFONDEUR * rv["taille_pixel"] / np.maximum(np.abs(cos), 1e-3)
    vu = dedans & (cos > 0) & (p <= rv["profondeur"][yi, xi] + tol) & pv["valide"][yi, xi]
    return {"x": np.clip(x, 0, ww - 1), "y": np.clip(y, 0, hh - 1), "cos": cos, "vu": vu,
            "bord": pv["poids_bord"][yi, xi]}


# --------------------------------------------------------------------------------------------- cuisson

def cuire(livre: str | Path, vues: list, sortie: str | Path, *, methode: str = METHODE_CUISSON,
          estimateur: Callable[[np.ndarray], dict[str, Any]] | None = None,
          vues_preparees: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """Cuit le relief des vues dans la carte de normales de `livre` et écrit `sortie`. Rend le rapport."""
    import normales_cuites as nc
    from juge_3d import rendu

    t0 = time.time()
    rapport: dict[str, Any] = {"schema": SCHEMA, "livre": str(livre), "sortie": str(sortie), "methode": methode,
                               "vues": [], "materiaux": [], "ecrit": False}
    if estimateur is None:
        import normales_estimees

        estimateur = lambda image: normales_estimees.estimer(image, methode)  # noqa: E731
    modele = rendu.charger(livre)
    if vues_preparees is None:
        vues_preparees = [preparer_vue(modele, v, estimateur) for v in vues]
    for pv in vues_preparees:
        rapport["vues"].append({k: v for k, v in pv.items() if k in ("nom", "camera", "panne", "methode")}
                               | ({"recalage_correlation": pv["recalage"].get("correlation_retenue")}
                                  if "recalage" in pv else {}))
    utiles = [pv for pv in vues_preparees if "rv" in pv]
    if not utiles:
        rapport["motif"] = "aucune vue utilisable"
        return rapport
    gltf, binaire, groupes = groupes_de_materiaux(livre)
    gltf2 = json.loads(json.dumps(gltf))
    vues_gltf: dict[int, bytes] = {}
    for g in groupes:
        ligne: dict[str, Any] = {"materiau": g["materiau"]}
        if "motif" in g:
            ligne["motif"] = g["motif"]
            rapport["materiaux"].append(ligne)
            continue
        tx = texels(g)
        facteur, octaves = facteur_effectif(g, tx)
        ligne.update({"texels": int(len(tx["texel"])), "facteur_de_resolution_effective": facteur,
                      "carte_d_origine": g["carte_d_origine"], "repere": g["repere"]})
        lr = longueur_resolue(g, tx, facteur)
        lam = lr["retenue"]
        ligne["longueur_d_onde_resolue"] = {k: (round(v, 9) if np.isfinite(v) else None) for k, v in lr.items()}
        somme = np.zeros((len(tx["texel"]), 3))
        poids = np.zeros(len(tx["texel"]))
        par_vue = []
        for pv in utiles:
            echelle = float(pv["rv"]["echelle"])
            sigma = max(SIGMA_PAR_LONGUEUR * lam * echelle, 0.5)
            e_bas = _filtre(pv, sigma)
            rg = regarder(pv, tx["point"], tx["n"])
            vu = rg["vu"]
            e = _unitaire(_bilineaire(pv["normales"], rg["x"], rg["y"]))
            eb = _unitaire(_bilineaire(e_bas, rg["x"], rg["y"]))
            # Cohérence : angle entre ē et la normale livrée, sous médiane + 3 écarts robustes (rampe à 6).
            ang = np.degrees(np.arccos(np.clip((eb * tx["livree"]).sum(axis=1), -1.0, 1.0)))
            if vu.sum() < 16:
                par_vue.append({"vue": pv["nom"], "texels_vus": int(vu.sum()), "panne": "trop peu de texels vus"})
                continue
            med = float(np.median(ang[vu]))
            mad = ROBUSTE * float(np.median(np.abs(ang[vu] - med))) + 1e-6
            z = (ang - med) / mad
            w_coh = np.clip((SIGMA_CONCORDANCE[1] - z) / (SIGMA_CONCORDANCE[1] - SIGMA_CONCORDANCE[0]), 0.0, 1.0)
            rho_vue = echelle * np.clip(rg["cos"], 0.0, 1.0)
            # La vue doit échantillonner la surface plus finement que ce que le modèle montre (2 pixels par
            # longueur d'onde résolue) ; rampe d'une octave.
            w_res = np.clip(rho_vue * lam / 2.0 - 1.0, 0.0, 1.0)
            wt = np.where(vu, w_res * w_coh * rg["bord"] * np.clip(rg["cos"], 0.0, 1.0), 0.0)
            candidat = _unitaire(tourner(e, eb, tx["livree"]))
            somme += wt[:, None] * candidat
            poids += wt
            ecart_detail = np.degrees(np.arccos(np.clip((candidat * tx["livree"]).sum(axis=1), -1, 1)))
            par_vue.append({"vue": pv["nom"], "sigma_px": round(sigma, 3), "texels_vus": int(vu.sum()),
                            "texels_touches": int((wt > 0).sum()),
                            "angle_coherence_mediane_deg": round(med, 3),
                            "relief_ajoute_deg": {"mediane": round(float(np.median(ecart_detail[wt > 0])), 3)
                                                  if (wt > 0).any() else None,
                                                  "p95": round(float(np.percentile(ecart_detail[wt > 0], 95)), 3)
                                                  if (wt > 0).any() else None}})
        ligne["par_vue"] = par_vue
        if not (poids > 0).any():
            ligne["motif"] = "aucun texel repris d'une vue"
            rapport["materiaux"].append(ligne)
            continue
        wtot = np.clip(poids, 0.0, 1.0)
        moyenne = _unitaire(np.where((poids > 0)[:, None], somme / np.maximum(poids, 1e-12)[:, None], tx["livree"]))
        final = _unitaire((1.0 - wtot)[:, None] * tx["livree"] + wtot[:, None] * moyenne)
        n_ts = _unitaire(np.column_stack([(final * tx["t"]).sum(1), (final * tx["b"]).sum(1), (final * tx["n"]).sum(1)]))
        h, w = tx["forme"]
        carte = g["carte"].reshape(-1, 3).copy()
        change = wtot > 0
        carte[tx["texel"][change]] = nc.coder(n_ts[change])
        couvert = np.zeros(h * w, bool)
        couvert[tx["texel"]] = True
        carte = nc.dilater(carte.reshape(h, w, 3), couvert.reshape(h, w))
        ligne["part_des_texels_modifies"] = round(float(change.mean()), 4)
        ligne["poids_moyen"] = round(float(wtot.mean()), 4)
        ligne.update(nc.remplacer_carte_de_normales(gltf2, vues_gltf, g["materiau"], carte,
                                                    g["primitives"][0]["jeu_uv"]))
        if g["repere"].startswith("reconstruit"):
            d = g["decalages"]
            for i, p in enumerate(g["primitives"]):
                t_monde = g["tangentes"][d[i]:d[i + 1]]
                lin = p["matrice"][:3, :3]
                t_loc = _unitaire(t_monde[:, :3] @ np.linalg.inv(lin).T)
                wsg = t_monde[:, 3] * np.sign(np.linalg.det(lin))
                acc = nc.ajouter_accesseur(gltf2, vues_gltf, np.column_stack([t_loc, wsg]), "VEC4")
                gltf2["meshes"][p["maillage"]]["primitives"][p["primitive"]]["attributes"]["TANGENT"] = acc
        ligne["cuit"] = True
        rapport["materiaux"].append(ligne)
    if not any(m.get("cuit") for m in rapport["materiaux"]):
        rapport["motif"] = rapport.get("motif") or "aucun matériau cuit"
        return rapport
    utilises = {i for i in vues_gltf if i < len(gltf2["bufferViews"])}
    Path(sortie).parent.mkdir(parents=True, exist_ok=True)
    nc.ecrire_glb(sortie, gltf2, binaire, {i: vues_gltf[i] for i in utilises})
    rapport["ecrit"] = True
    rapport["duree_s"] = round(time.time() - t0, 1)
    return rapport


# ------------------------------------------------------------------------------------------------ juge

def juger(livre: str | Path, vues_preparees: list[dict[str, Any]]) -> dict[str, Any]:
    """Accord du relief livré avec des normales estimées (préparées par un estimateur qui n'a PAS cuit) : pour
    chaque vue, angle médian entre normale livrée et estimée, et corrélation du DÉTAIL (écart de la normale livrée à
    la normale interpolée du maillage, contre l'écart de l'estimée, ramenée sur la normale interpolée par la
    rotation ē → n, à la même échelle σ). Pondéré par cos θ et la distance au bord."""
    gltf, binaire, groupes = groupes_de_materiaux(livre)
    r: dict[str, Any] = {"livre": str(livre), "vues": []}
    utiles = [pv for pv in vues_preparees if "rv" in pv]
    cumul = {pv["nom"]: {"angles": [], "n": 0.0, "a": 0.0, "b": 0.0} for pv in utiles}
    for g in groupes:
        if "motif" in g:
            continue
        tx = texels(g)
        facteur, _ = facteur_effectif(g, tx)
        lam = longueur_resolue(g, tx, facteur)["retenue"]
        for pv in utiles:
            sigma = max(SIGMA_PAR_LONGUEUR * lam * float(pv["rv"]["echelle"]), 0.5)
            rg = regarder(pv, tx["point"], tx["n"])
            w = np.where(rg["vu"], np.clip(rg["cos"], 0, 1) * rg["bord"], 0.0)
            sel = w > 0
            if not sel.any():
                continue
            w = w[sel]
            e = _unitaire(_bilineaire(pv["normales"], rg["x"][sel], rg["y"][sel]))
            eb = _unitaire(_bilineaire(_filtre(pv, sigma), rg["x"][sel], rg["y"][sel]))
            n, liv = tx["n"][sel], tx["livree"][sel]
            c = cumul[pv["nom"]]
            c["angles"].append(np.degrees(np.arccos(np.clip((e * liv).sum(1), -1, 1))))
            d_liv = liv - n * (liv * n).sum(1, keepdims=True)
            d_est = tourner(e, eb, n)
            d_est = d_est - n * (d_est * n).sum(1, keepdims=True)
            c["n"] += float((w[:, None] * d_liv * d_est).sum())
            c["a"] += float((w[:, None] * d_liv ** 2).sum())
            c["b"] += float((w[:, None] * d_est ** 2).sum())

    def accord(n: float, a: float, b: float) -> float:
        return round(n / np.sqrt(a * b), 4) if a > 0 and b > 0 else 0.0

    tous = []
    for nom, c in cumul.items():
        if not c["angles"]:
            continue
        ang = np.concatenate(c["angles"])
        tous.append(ang)
        r["vues"].append({"vue": nom, "angle_median_deg": round(float(np.median(ang)), 3),
                          "accord_du_detail": accord(c["n"], c["a"], c["b"])})
    if not tous:
        r.update(mesurable=False, motif="aucune vue ne voit la surface")
        return r
    r.update(mesurable=True, angle_median_deg=round(float(np.median(np.concatenate(tous))), 3),
             accord_du_detail=accord(sum(c["n"] for c in cumul.values()), sum(c["a"] for c in cumul.values()),
                                     sum(c["b"] for c in cumul.values())))
    return r


def affiner(livre: str | Path, vues: list, sortie: str | Path, *, estimateur_cuisson=None, estimateur_juge=None
            ) -> dict[str, Any]:
    """Cuit, puis juge avant/après avec l'autre estimateur ; n'adopte que si l'accord du détail monte sans que
    l'angle médian monte. Rend {"adopte", "glb", "motif", "cuisson", "juge_avant", "juge_apres"}."""
    from juge_3d import rendu
    import normales_estimees

    r: dict[str, Any] = {"adopte": False, "glb": str(livre)}
    estimateur_cuisson = estimateur_cuisson or (lambda im: normales_estimees.estimer(im, METHODE_CUISSON))
    estimateur_juge = estimateur_juge or (lambda im: normales_estimees.estimer(im, METHODE_JUGE))
    cuisson = cuire(livre, vues, sortie, estimateur=estimateur_cuisson)
    r["cuisson"] = cuisson
    if not cuisson.get("ecrit"):
        r["motif"] = "cuisson non écrite : %s" % cuisson.get("motif")
        return r
    modele = rendu.charger(livre)
    from texture_reference_hd import Vue

    vues_juge = [preparer_vue(modele, Vue(v.image, dict(v.camera) if v.camera else None, v.nom), estimateur_juge)
                 for v in vues]
    r["juge_vues"] = [{k: pv.get(k) for k in ("nom", "panne", "methode")} for pv in vues_juge]
    avant, apres = juger(livre, vues_juge), juger(sortie, vues_juge)
    r["juge_avant"], r["juge_apres"] = avant, apres
    if not (avant.get("mesurable") and apres.get("mesurable")):
        r["motif"] = "juge non mesurable : %s" % (apres.get("motif") or avant.get("motif"))
    elif apres["accord_du_detail"] > avant["accord_du_detail"] and apres["angle_median_deg"] <= avant["angle_median_deg"]:
        r.update(adopte=True, glb=str(sortie), motif="accord du détail %.4f → %.4f, angle médian %.3f → %.3f°" % (
            avant["accord_du_detail"], apres["accord_du_detail"], avant["angle_median_deg"],
            apres["angle_median_deg"]))
    else:
        r["motif"] = "refusé par le juge : accord du détail %.4f → %.4f, angle médian %.3f → %.3f°" % (
            avant["accord_du_detail"], apres["accord_du_detail"], avant["angle_median_deg"],
            apres["angle_median_deg"])
    if not r["adopte"]:
        Path(sortie).unlink(missing_ok=True)
    return r


def main(arguments: list[str] | None = None) -> int:
    from texture_reference_hd import Vue, _lire_rgba

    a = argparse.ArgumentParser(prog="python -m relief_depuis_vues", description=__doc__.split("\n")[0])
    a.add_argument("livre")
    a.add_argument("sortie")
    a.add_argument("--vue", action="append", required=True, help="image RGBA d'une vue (caméra cherchée par le juge)")
    a.add_argument("--rapport")
    o = a.parse_args(sys.argv[1:] if arguments is None else arguments)
    vues = [Vue(_lire_rgba(v), None, Path(v).stem) for v in o.vue]
    r = affiner(o.livre, vues, o.sortie)
    texte = json.dumps(r, ensure_ascii=False, indent=1, default=float)
    if o.rapport:
        Path(o.rapport).write_text(texte)
    print(texte)
    return 0 if r["adopte"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
